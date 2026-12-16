"""精确统计 10 道 Python 摸底测试的所有指标并核对数据库隔离与五页签内容。"""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_10runs.json"
DIAG_PATH = ROOT / "benchmark_python_fill" / "results" / "deep_diagnosis.json"
GT_PATH = ROOT / "benchmark_python_fill" / "ground_truth" / "problems.json"

runs = json.loads(RES_PATH.read_text(encoding="utf-8"))
diags = {d["id"]: d for d in json.loads(DIAG_PATH.read_text(encoding="utf-8"))}
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

print("=== 1. 数据库隔离核对 ===")
for label, p in [
    ("正式错题库", ROOT / "backend" / "storage" / "mistakes.sqlite3"),
    ("测试错题库(p174/test)", ROOT / "backend" / "storage" / "test" / "mistakes.sqlite3"),
]:
    if p.exists():
        mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        conn = sqlite3.connect(p)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        langs = []
        if "attempts" in tables:
            langs = conn.execute(
                "SELECT json_extract(snapshot, '$.evidence.submission.language'), COUNT(*) FROM attempts GROUP BY 1"
            ).fetchall()
        print(f"  {label}: path={p} mtime={mtime} langs={langs}")
    else:
        print(f"  {label}: NOT EXISTS ({p})")

print("\n=== 2. 10 题核心指标汇总 ===")
tot_calls = sum(len(r["delta_calls"]) for r in runs)
second_calls = [r["id"] for r in runs if len(r["delta_calls"]) >= 2]
ok_runs = [r for r in runs if r["http_status"] == 200]
fail_runs = [r["id"] for r in runs if r["http_status"] != 200]

all_tokens = [sum(c.get("tokens") or 0 for c in r["delta_calls"]) for r in runs]
ok_in_tokens = [r["response"]["usage"]["prompt_tokens"] for r in ok_runs]
ok_out_tokens = [r["response"]["usage"]["completion_tokens"] for r in ok_runs]
ok_tot_tokens = [r["response"]["usage"]["total_tokens"] for r in ok_runs]
all_secs = [r["total_sec"] for r in runs]

# 检查 P09 沙箱耗时（runs 中有 elapsed_ms）
p09_ev = diags["P09"].get("fill_review_view_runs") or []
p09_sandbox_ms = sum(x.get("elapsed_ms") or 0 for x in p09_ev)

print(f"  HTTP 200: {len(ok_runs)}/10, 失败: {fail_runs}")
print(f"  总模型调用次数: {tot_calls} 次; 二次请求触发: {len(second_calls)}/10 ({len(second_calls)*10}%) -> {second_calls}")
print(f"  全10题(含502日志) total_tokens: sum={sum(all_tokens)}, avg={statistics.mean(all_tokens):.1f}, median={statistics.median(all_tokens):.1f}")
print(f"  成功8题 API usage: in_sum={sum(ok_in_tokens)} (avg={statistics.mean(ok_in_tokens):.1f}), out_sum={sum(ok_out_tokens)} (avg={statistics.mean(ok_out_tokens):.1f}), tot_sum={sum(ok_tot_tokens)} (avg={statistics.mean(ok_tot_tokens):.1f}, med={statistics.median(ok_tot_tokens):.1f})")
print(f"  完整任务耗时(10题): avg={statistics.mean(all_secs):.2f}s, median={statistics.median(all_secs):.2f}s, min={min(all_secs):.2f}s, max={max(all_secs):.2f}s")
print(f"  P09 填空沙箱实测耗时: {p09_sandbox_ms} ms ({p09_sandbox_ms/1000:.2f}s)")

print("\n=== 3. 逐题明细表数据 ===")
for r in runs:
    pid = r["id"]
    d = diags[pid]
    gt = gts[pid]
    tok_log = sum(c.get("tokens") or 0 for c in r["delta_calls"])
    usage = (r.get("response") or {}).get("usage") or {}
    ls = (r.get("response") or {}).get("local_source") or {}
    pc = ls.get("python_check") or {}
    print(
        f"  {pid} | {r['problem_type']:16s} | {r['style']:17s} | HTTP={r['http_status']} | "
        f"calls={len(r['delta_calls'])} | detail={[(c.get('low'), c.get('high')) for c in r['delta_calls']]} | "
        f"tok={tok_log} (in={usage.get('prompt_tokens')}, out={usage.get('completion_tokens')}) | "
        f"sec={r['total_sec']}s | lang={d.get('generated_lang')} | pc={pc.get('status')} | "
        f"new_mistakes={len(r['new_mistake_sids'])}"
    )

print("\n=== 4. 校验每题存储回复中整题讲解与样例推演内容 ===")
conn = sqlite3.connect(ROOT / "backend" / "storage" / "test" / "p174" / "chat.sqlite3")
conn.row_factory = sqlite3.Row
for r in ok_runs:
    pid = r["id"]
    cid = r["response"]["conversation_id"]
    row = conn.execute("SELECT content FROM messages WHERE conversation_id=? AND role='assistant' ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
    txt = row["content"] if row else ""
    has_1 = "一、" in txt
    has_2 = "二、" in txt
    has_3 = "三、" in txt
    has_4 = "四、" in txt
    has_trace = ("样例推演" in txt) or ("输入" in txt and "输出" in txt)
    print(f"  {pid}: sections=({has_1},{has_2},{has_3},{has_4}) trace_like={has_trace} len={len(txt)}")
