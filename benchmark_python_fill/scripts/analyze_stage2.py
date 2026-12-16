"""精确统计第二阶段 10 题复测结果，并与第一阶段做严格口径对比。"""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
S1_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_10runs.json"
S2_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_stage2_10runs.json"
GT_PATH = ROOT / "benchmark_python_fill" / "ground_truth" / "problems.json"

s1 = json.loads(S1_PATH.read_text(encoding="utf-8"))
s2 = json.loads(S2_PATH.read_text(encoding="utf-8"))
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

print("=== 1. 数据库隔离 & 错题库统计核对 ===")
prod_db = ROOT / "backend" / "storage" / "mistakes.sqlite3"
print(
    f"  正式错题库: exists={prod_db.exists()} "
    f"mtime={datetime.fromtimestamp(prod_db.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S') if prod_db.exists() else None}"
)
print(f"  测试错题库 stats 变化: before={s2[0]['stats_before']} -> after={s2[-1]['stats_after']}")
for r in s2:
    if r["stats_before"] != r["stats_after"] or r["new_mistake_sids"]:
        print(f"    {r['id']}: before={r['stats_before']} after={r['stats_after']} new_sids={r['new_mistake_sids']}")

print("\n=== 2. 第二阶段逐题详表 ===")
located_set_all = 0
cand_set_all = 0
unver_set_all = 0
fp_all = 0
expected_wrong_total = 0
expected_correct_verified = 0
strict_pass_ids = []
sandbox_runs_total = 0
sandbox_ms_total = 0

for r in s2:
    pid = r["id"]
    gt = gts[pid]
    exp_wrong = set(gt["expected_wrong_slots"])
    exp_correct = set(gt["slot_ids"]) - exp_wrong
    if gt["problem_type"] == "fill_wrong":
        expected_wrong_total += len(exp_wrong)

    ls = (r.get("response") or {}).get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    ev = frv.get("evidence") or {}
    blanks = ev.get("blanks") or []
    runs = ev.get("runs") or []
    cards = frv.get("cards") or []

    sandbox_runs_total += len(runs)
    sandbox_ms_total += sum(x.get("elapsed_ms") or 0 for x in runs)

    loc_ids = sorted(b["id"] for b in blanks if b.get("attribution") in {"located", "single"})
    cand_ids = sorted(b["id"] for b in blanks if b.get("attribution") == "candidate")
    unver_ids = sorted(b["id"] for b in blanks if b.get("attribution") == "unverified")
    match_ids = sorted(b["id"] for b in blanks if b.get("attribution") == "matches")
    orig_status = runs[0].get("status") if runs else None
    ref_status = pc.get("status")

    # 误判：预期正确空位被判为 located/single 或 candidate
    fp_ids = sorted((set(loc_ids) | set(cand_ids)) & exp_correct)
    fp_all += len(fp_ids)
    if gt["problem_type"] == "fill_wrong":
        located_set_all += len(set(loc_ids) & exp_wrong)
        cand_set_all += len(set(cand_ids) & exp_wrong)
        unver_set_all += len(set(unver_ids) & exp_wrong)
    if blanks:
        expected_correct_verified += len(exp_correct)

    # 严格通过判定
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
        strict_pass_ids.append(pid)

    usage = (r.get("response") or {}).get("usage") or {}
    print(
        f"{pid} | msg={r['msg_id']} | {gt['problem_type']:16s} | HTTP={r['http_status']} | "
        f"calls={len(r['delta_calls'])} | tok={usage.get('total_tokens')} | "
        f"tot={r['total_sec']}s (mdl={r['model_sec']}s) | "
        f"orig={orig_status} ref={ref_status} | "
        f"exp={sorted(exp_wrong)} loc={loc_ids} cand={cand_ids} unver={unver_ids} fp={fp_ids} | "
        f"strict={strict_ok}"
    )
    if blanks:
        print("   answers:", {b["id"]: b.get("answer") for b in blanks})

print("\n=== 3. 第二阶段汇总指标 ===")
s2_toks = [(r["response"]["usage"]["total_tokens"]) for r in s2]
s2_in = [(r["response"]["usage"]["prompt_tokens"]) for r in s2]
s2_out = [(r["response"]["usage"]["completion_tokens"]) for r in s2]
s2_secs = [r["total_sec"] for r in s2]
s2_msecs = [r["model_sec"] for r in s2]
s2_calls = sum(len(r["delta_calls"]) for r in s2)
s2_second = [r["id"] for r in s2 if len(r["delta_calls"]) >= 2]

print(f"  HTTP 200: {sum(1 for r in s2 if r['http_status']==200)}/10")
print(f"  修正版 passed: {sum(1 for r in s2 if ((r.get('response') or {}).get('local_source') or {}).get('python_check', {}).get('status')=='passed')}/10")
print(f"  错空实测定位 (located/single): {located_set_all}/{expected_wrong_total} ({located_set_all/expected_wrong_total*100:.1f}%)")
print(f"  错空总召回 (loc+cand): {located_set_all+cand_set_all}/{expected_wrong_total} ({(located_set_all+cand_set_all)/expected_wrong_total*100:.1f}%)")
print(f"  已验证正确空误判: {fp_all}/{expected_correct_verified}")
print(f"  整题严格通过: {len(strict_pass_ids)}/10 -> {strict_pass_ids}")
print(f"  模型调用总次数: {s2_calls} 次, 二次触发: {len(s2_second)}/10 -> {s2_second}")
print(f"  Token: sum={sum(s2_toks)}, avg={statistics.mean(s2_toks):.1f}, med={statistics.median(s2_toks):.1f} (in_avg={statistics.mean(s2_in):.1f}, out_avg={statistics.mean(s2_out):.1f})")
print(f"  耗时: total_avg={statistics.mean(s2_secs):.2f}s (med={statistics.median(s2_secs):.2f}s), model_avg={statistics.mean(s2_msecs):.2f}s")
print(f"  填空沙箱总运行次数: {sandbox_runs_total} 次 (总耗时 {sandbox_ms_total/1000:.2f}s)")
