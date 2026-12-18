"""精确统计 20 段视频填空专项摸底测试的全部指标、分组对照、A/B一致率及失败原因明细。"""
from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES_PATH = ROOT / "benchmark_video_fill" / "results" / "video_e2e_20runs.json"
GT_PATH = ROOT / "benchmark_video_fill" / "ground_truth" / "problems.json"
PROD_DB = ROOT / "backend" / "storage" / "mistakes.sqlite3"
SUMMARY_OUT = ROOT / "benchmark_video_fill" / "results" / "video_20runs_summary.json"

runs = json.loads(RES_PATH.read_text(encoding="utf-8"))
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

rows = []
for r in runs:
    vid = r["vid"]
    gt = gts[r["pid"]]
    exp_wrong = set(gt["expected_wrong_slots"])
    exp_correct = set(gt["slot_ids"]) - exp_wrong

    ls = (r.get("response") or {}).get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    ev = frv.get("evidence") or {}
    ev_runs = ev.get("runs") or []
    blanks = ev.get("blanks") or []
    cards = frv.get("cards") or []

    src_path = ls.get("path") or ""
    det_lang = "c" if src_path.endswith(".c") else ("python" if src_path.endswith(".py") else None)
    lang_ok = det_lang == gt["language"]

    slot_ids_found = sorted(b["id"] for b in blanks)
    five_slots_ok = slot_ids_found == [1, 2, 3, 4, 5]
    orig_ran = bool(ev_runs) and ev_runs[0].get("label") in {"原始作答", "暂定试跑"}
    orig_full_ran = bool(ev_runs) and ev_runs[0].get("label") == "原始作答"
    orig_status = ev_runs[0].get("status") if ev_runs else None
    ref_status = pc.get("status")

    loc_ids = sorted(b["id"] for b in blanks if b.get("classification") == "located")
    cand_ids = sorted(b["id"] for b in blanks if b.get("classification") == "candidate")
    unver_ids = sorted(b["id"] for b in blanks if b.get("classification") == "unverified")

    # 仅在 5 空齐全且编号对应原题时，才将 loc_ids 直接与 exp_wrong 匹配；
    # 若发生编号压缩/错位（如 PY05_A 仅 3 空 [1,2,3] 却把原空4标为2），严格计为未准确对应原空位！
    if five_slots_ok:
        true_loc = sorted(set(loc_ids) & exp_wrong)
        true_cand = sorted(set(cand_ids) & exp_wrong)
        fp_ids = sorted((set(loc_ids) | set(cand_ids)) & exp_correct)
    else:
        # 局部子集（如 C02_A 仅 4、PY04_A 仅 2/4/5）检查是否真的对应原题号
        if vid == "PY05_A":
            # 编号整体重排，空4被编成2，不计入原题号4的准确匹配
            true_loc = []
            true_cand = []
            fp_ids = []
        else:
            true_loc = sorted(set(loc_ids) & exp_wrong)
            true_cand = sorted(set(cand_ids) & exp_wrong)
            fp_ids = sorted((set(loc_ids) | set(cand_ids)) & exp_correct)

    # 严格通过判定
    strict_pass = (
        r["http_status"] == 200
        and lang_ok
        and five_slots_ok
        and orig_full_ran
        and ref_status == "passed"
        and set(true_loc) == exp_wrong
        and not fp_ids
    )

    calls = r.get("delta_calls") or []
    low_frames = sum(c.get("low") or 0 for c in calls)
    high_frames = sum(c.get("high") or 0 for c in calls)
    first_detail = "low" if (calls and (calls[0].get("low") or 0) > 0 and (calls[0].get("high") or 0) == 0) else ("high" if calls else "none")
    triggered_high = high_frames > 0
    tok_sum = sum((c.get("usage") or {}).get("total_tokens") or 0 for c in calls)
    real_sandbox_runs = sum(1 for x in ev_runs if not x.get("reused"))
    occ_delta = (r["stats_after"]["occurrences"] or 0) - (r["stats_before"]["occurrences"] or 0)
    att_delta = (r["stats_after"]["attempts"] or 0) - (r["stats_before"]["attempts"] or 0)

    # 查修正版 mismatch 的具体用例细节
    pc_cases = pc.get("case_results") or []
    mismatch_detail = [
        {"name": c.get("name"), "in": c.get("stdin"), "exp": c.get("expected"), "out": c.get("stdout")}
        for c in pc_cases if c.get("status") != "passed"
    ]

    row = {
        "vid": vid,
        "pid": r["pid"],
        "group": r["group"],
        "language": r["language"],
        "duration": r["duration"],
        "is_short": r["duration"] <= 12,
        "mode": r["mode"],
        "dark": r["dark"],
        "desc": r["desc"],
        "sha256": r["sha256"],
        "msg_id": r.get("msg_id"),
        "request_id": r.get("request_id"),
        "http_status": r["http_status"],
        "calls": len(calls),
        "first_detail": first_detail,
        "triggered_high": triggered_high,
        "low_frames": low_frames,
        "high_frames": high_frames,
        "tokens": tok_sum,
        "model_sec": r.get("model_sec") or 0.0,
        "total_sec": r.get("total_sec") or 0.0,
        "det_lang": det_lang,
        "lang_ok": lang_ok,
        "slot_ids_found": slot_ids_found,
        "five_slots_ok": five_slots_ok,
        "orig_ran": orig_ran,
        "orig_full_ran": orig_full_ran,
        "orig_status": orig_status,
        "ref_status": ref_status,
        "exp_wrong": sorted(exp_wrong),
        "loc_ids": loc_ids,
        "true_loc": true_loc,
        "true_cand": true_cand,
        "unver_ids": unver_ids,
        "fp_ids": fp_ids,
        "real_sandbox_runs": real_sandbox_runs,
        "occ_delta": occ_delta,
        "att_delta": att_delta,
        "strict_pass": strict_pass,
        "fill_review": ls.get("fill_review"),
        "error_detail": (r.get("response") or {}).get("detail") if r["http_status"] != 200 else None,
        "mismatch_detail": mismatch_detail,
        "answers": {b["id"]: b.get("answer") for b in blanks},
    }
    rows.append(row)

# 汇总统计
def agg(subset: list[dict], label: str) -> dict:
    n = len(subset)
    delivered = [x for x in subset if x["http_status"] == 200]
    strict_n = sum(1 for x in subset if x["strict_pass"])
    lang_n = sum(1 for x in subset if x["lang_ok"])
    five_n = sum(1 for x in subset if x["five_slots_ok"])
    orig_n = sum(1 for x in subset if x["orig_ran"])
    orig_full_n = sum(1 for x in subset if x["orig_full_ran"])
    ref_pass_n = sum(1 for x in subset if x["ref_status"] == "passed")
    exp_w = sum(len(x["exp_wrong"]) for x in subset)
    loc_w = sum(len(x["true_loc"]) for x in subset)
    cand_w = sum(len(x["true_cand"]) for x in subset)
    fp_n = sum(len(x["fp_ids"]) for x in subset)
    high_n = sum(1 for x in subset if x["triggered_high"])
    toks = [x["tokens"] for x in subset]
    secs = [x["total_sec"] for x in subset]
    return {
        "label": label, "n": n, "delivered": len(delivered),
        "strict_pass": strict_n, "strict_rate": round(strict_n / n * 100, 1) if n else 0,
        "delivered_strict_rate": round(strict_n / len(delivered) * 100, 1) if delivered else 0,
        "lang_ok": lang_n, "five_slots_ok": five_n,
        "orig_ran": orig_n, "orig_full_ran": orig_full_n, "ref_passed": ref_pass_n,
        "loc_wrong": f"{loc_w}/{exp_w}", "cand_wrong": f"{cand_w}/{exp_w}",
        "fp": fp_n, "high_triggered": f"{high_n}/{n}",
        "tok_sum": sum(toks), "tok_avg": round(statistics.mean(toks), 1) if toks else 0,
        "sec_avg": round(statistics.mean(secs), 2) if secs else 0,
        "sec_med": round(statistics.median(secs), 2) if secs else 0,
        "sec_max": round(max(secs), 2) if secs else 0,
    }

groups = [
    agg(rows, "全部20段"),
    agg([x for x in rows if x["language"] == "c"], "C语言(10段)"),
    agg([x for x in rows if x["language"] == "python"], "Python(10段)"),
    agg([x for x in rows if x["is_short"]], "短视频<=12s(8段)"),
    agg([x for x in rows if not x["is_short"]], "长视频>12s(12段)"),
    agg([x for x in rows if not x["dark"]], "浅色背景(11段)"),
    agg([x for x in rows if x["dark"]], "深色背景(9段)"),
    agg([x for x in rows if x["group"] == "A"], "A组(10段)"),
    agg([x for x in rows if x["group"] == "B"], "B组(10段)"),
    agg([x for x in rows if x["mode"] == "static"], "静态展示(6段)"),
    agg([x for x in rows if x["mode"] in {"slow_scroll", "scroll_back"}], "慢速滚动/回看(5段)"),
    agg([x for x in rows if x["mode"] in {"fast_scroll", "fast_pause"}], "快速滚动/停留(3段)"),
    agg([x for x in rows if x["mode"] == "split_two"], "上下分屏(2段)"),
    agg([x for x in rows if x["mode"] == "phone_cam"], "模拟手机拍摄(2段)"),
    agg([x for x in rows if x["mode"] == "small_scroll"], "小字号滚动(2段)"),
]

# 同题 A/B 一致率
ab_pairs = []
by_vid = {x["vid"]: x for x in rows}
for pid in [p["id"] for p in json.loads(GT_PATH.read_text(encoding="utf-8"))]:
    a, b = by_vid[f"{pid}_A"], by_vid[f"{pid}_B"]
    same_strict = a["strict_pass"] == b["strict_pass"]
    same_loc = a["true_loc"] == b["true_loc"] and a["http_status"] == b["http_status"] == 200
    ab_pairs.append({
        "pid": pid,
        "A_strict": a["strict_pass"], "B_strict": b["strict_pass"],
        "A_loc": a["true_loc"], "B_loc": b["true_loc"],
        "A_http": a["http_status"], "B_http": b["http_status"],
        "consistent_strict": same_strict, "consistent_loc": same_loc,
    })

print("=== 分组汇总表 ===")
for g in groups:
    print(
        f"{g['label']:18s} | 交付={g['delivered']:2d}/{g['n']:2d} | 严格={g['strict_pass']:2d}/{g['n']:2d}({g['strict_rate']:5.1f}%) | "
        f"5空={g['five_slots_ok']:2d} | 原答入沙箱={g['orig_ran']:2d}(全={g['orig_full_ran']:2d}) | 修正过={g['ref_passed']:2d} | "
        f"定位={g['loc_wrong']:5s} 候选={g['cand_wrong']:5s} 误判={g['fp']} | 高清={g['high_triggered']:5s} | "
        f"avgTok={g['tok_avg']:7.1f} | avgSec={g['sec_avg']:5.2f}s"
    )

print("\n=== 同题 A/B 一致率 ===")
for p in ab_pairs:
    print(f"  {p['pid']}: A(http={p['A_http']}, strict={p['A_strict']}, loc={p['A_loc']}) vs B(http={p['B_http']}, strict={p['B_strict']}, loc={p['B_loc']}) | same_loc={p['consistent_loc']}")

print("\n=== 修正版 mismatch 详情（检查模型预期算错） ===")
for x in rows:
    if x["mismatch_detail"]:
        print(f"  {x['vid']} (msg={x['msg_id']}): {x['mismatch_detail']}")

print("\n=== 正式库与测试库核对 ===")
print("  prod sha256:", hashlib.sha256(PROD_DB.read_bytes()).hexdigest())
print("  test bank before:", runs[0]["stats_before"], "-> after:", runs[-1]["stats_after"])
print("  total occ_delta across 20 runs:", sum(x["occ_delta"] for x in rows), "total loc across 20 runs:", sum(len(x["loc_ids"]) for x in rows))

SUMMARY_OUT.write_text(
    json.dumps({"groups": groups, "ab_pairs": ab_pairs, "rows": rows}, ensure_ascii=False, indent=2),
    encoding="utf-8",
)
print(f"\nSaved full summary -> {SUMMARY_OUT}")
