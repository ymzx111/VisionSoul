"""精确统计第三阶段 10 题原图实测结果，并与第一、第二阶段做严格口径对比。"""
from __future__ import annotations

import json
import statistics
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
S3_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_stage3_10runs.json"
GT_PATH = ROOT / "benchmark_python_fill" / "ground_truth" / "problems.json"

s3 = json.loads(S3_PATH.read_text(encoding="utf-8"))
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

print("=== 1. 正式错题库与测试错题库核对 ===")
prod_db = ROOT / "backend" / "storage" / "mistakes.sqlite3"
print(f"  正式错题库 mtime={datetime.fromtimestamp(prod_db.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')}")
print(f"  测试错题库 stats: before={s3[0]['stats_before']} -> after={s3[-1]['stats_after']}")

print("\n=== 2. P05 502 原因与 P07 收录核对 ===")
for r in s3:
    if r["id"] == "P05":
        print("  P05 HTTP=", r["http_status"], "resp=", r.get("response"), "calls=", len(r["delta_calls"]))
        for i, c in enumerate(r["delta_calls"], 1):
            print(f"    call {i}: usage={c.get('usage')} elapsed={c.get('elapsed_sec')}s")
    if r["id"] == "P07":
        ev = (((r.get("response") or {}).get("local_source") or {}).get("fill_review_view") or {}).get("evidence") or {}
        cards = (((r.get("response") or {}).get("local_source") or {}).get("fill_review_view") or {}).get("cards") or []
        print("  P07 cards:", [(c.get("id"), c.get("classification"), c.get("answer"), c.get("replacement")) for c in cards])
        print("  P07 bank_before=", r["stats_before"], "bank_after=", r["stats_after"])

print("\n=== 3. 第三阶段逐题完整统计 ===")
loc_total = 0
cand_total = 0
unver_wrong_total = 0
unver_correct_total = 0
fp_total = 0
exp_wrong_total = 0
strict_pass = []
real_runs_list = []
all_tokens = []
all_secs = []
all_msecs = []
tot_calls = 0

for r in s3:
    pid = r["id"]
    gt = gts[pid]
    exp_wrong = set(gt["expected_wrong_slots"])
    exp_correct = set(gt["slot_ids"]) - exp_wrong
    if gt["problem_type"] == "fill_wrong":
        exp_wrong_total += len(exp_wrong)

    ls = (r.get("response") or {}).get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    ev = frv.get("evidence") or {}
    blanks = ev.get("blanks") or []
    runs = ev.get("runs") or []

    real_runs = sum(1 for x in runs if not x.get("reused"))
    reused_runs = sum(1 for x in runs if x.get("reused"))
    if runs:
        real_runs_list.append((pid, real_runs, reused_runs))

    loc_ids = sorted(b["id"] for b in blanks if b.get("classification") == "located")
    cand_ids = sorted(b["id"] for b in blanks if b.get("classification") == "candidate")
    unver_ids = sorted(b["id"] for b in blanks if b.get("classification") == "unverified")
    orig_status = runs[0].get("status") if runs else None
    ref_status = pc.get("status")

    fp_ids = sorted((set(loc_ids) | set(cand_ids)) & exp_correct)
    fp_total += len(fp_ids)
    if gt["problem_type"] == "fill_wrong":
        loc_total += len(set(loc_ids) & exp_wrong)
        cand_total += len(set(cand_ids) & exp_wrong)
        unver_wrong_total += len(set(unver_ids) & exp_wrong)
    unver_correct_total += len(set(unver_ids) & exp_correct)

    strict_ok = False
    if gt["problem_type"] == "complete":
        strict_ok = (r["http_status"] == 200 and ref_status == "passed" and not ev and not ls.get("fill_review"))
    elif gt["problem_type"] == "fill_blank":
        fr = ls.get("fill_review") or []
        strict_ok = (r["http_status"] == 200 and ref_status == "passed" and bool(fr) and fr[0][0] == "待提供作答" and r["stats_before"] == r["stats_after"])
    elif gt["problem_type"] == "fill_all_correct":
        strict_ok = (r["http_status"] == 200 and orig_status == "passed" and ref_status == "passed" and not fp_ids and r["stats_before"] == r["stats_after"])
    elif gt["problem_type"] == "fill_wrong":
        strict_ok = (r["http_status"] == 200 and orig_status is not None and ref_status == "passed" and set(loc_ids) == exp_wrong and not fp_ids)
    if strict_ok:
        strict_pass.append(pid)

    tok_sum = sum((c.get("usage") or {}).get("total_tokens") or 0 for c in r["delta_calls"])
    all_tokens.append(tok_sum)
    all_secs.append(r["total_sec"])
    all_msecs.append(r["model_sec"])
    tot_calls += len(r["delta_calls"])

    occ_d = (r["stats_after"]["occurrences"] or 0) - (r["stats_before"]["occurrences"] or 0)
    print(
        f"{pid} | msg={r['msg_id']} | HTTP={r['http_status']} | calls={len(r['delta_calls'])} | "
        f"tok={tok_sum} | tot={r['total_sec']}s (mdl={r['model_sec']}s) | "
        f"real_runs={real_runs}(+{reused_runs}reused) | orig={orig_status} ref={ref_status} | "
        f"exp={sorted(exp_wrong)} loc={loc_ids} cand={cand_ids} unver={unver_ids} fp={fp_ids} | "
        f"+occ={occ_d} | strict={strict_ok}"
    )

print("\n=== 4. 第三阶段汇总 ===")
print(f"  HTTP 200: {sum(1 for r in s3 if r['http_status']==200)}/10")
print(f"  修正版 passed: {sum(1 for r in s3 if ((r.get('response') or {}).get('local_source') or {}).get('python_check', {}).get('status')=='passed')}/10")
print(f"  有作答原答进入沙箱: {sum(1 for r in s3 if gts[r['id']]['problem_type'] in {'fill_wrong','fill_all_correct'} and (((r.get('response') or {}).get('local_source') or {}).get('fill_review_view') or {}).get('evidence', {}).get('runs'))}/8")
print(f"  错空实测定位: {loc_total}/{exp_wrong_total} ({loc_total/exp_wrong_total*100:.1f}%)")
print(f"  错空候选: {cand_total}/{exp_wrong_total}, 错空未验证: {unver_wrong_total}/{exp_wrong_total}")
print(f"  正确空误判: {fp_total}, 正确空未验证: {unver_correct_total}")
print(f"  整题严格通过: {len(strict_pass)}/10 -> {strict_pass}")
print(f"  模型调用总次数: {tot_calls} 次 (二次率 {sum(1 for r in s3 if len(r['delta_calls'])>=2)}/10)")
print(f"  Token (全10题含502): sum={sum(all_tokens)}, avg={statistics.mean(all_tokens):.1f}, med={statistics.median(all_tokens):.1f}")
print(f"  耗时: total_avg={statistics.mean(all_secs):.2f}s (med={statistics.median(all_secs):.2f}s), model_avg={statistics.mean(all_msecs):.2f}s")
print(f"  最大真实沙箱次数: {max(x[1] for x in real_runs_list)} (全部 <= 5: {all(x[1] <= 5 for x in real_runs_list)})")
