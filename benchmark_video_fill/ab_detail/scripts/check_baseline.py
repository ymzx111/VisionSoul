"""核对 P199 指定的 8 段原视频 SHA256、ground truth 及 P198 A 组记录的可比性。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "benchmark_video_fill"
VIDS = ["C01_A", "C02_A", "C03_B", "C04_B", "PY01_A", "PY03_B", "PY04_A", "PY05_A"]

problems = {p["id"]: p for p in json.loads((BASE / "ground_truth" / "problems.json").read_text("utf-8"))}
manifest = {m["vid"]: m for m in json.loads((BASE / "videos" / "manifest.json").read_text("utf-8"))}
p198_runs = {r["vid"]: r for r in json.loads((BASE / "results" / "video_e2e_20runs.json").read_text("utf-8"))}

print("=== 8 段视频 SHA256 & Ground Truth & P198 A组记录核对 ===")
for vid in VIDS:
    m = manifest[vid]
    pid = m.get("problem_id") or m.get("pid") or vid.split("_")[0]
    p = problems[pid]
    mp4 = BASE / "videos" / m["mp4_file"]
    sha_now = hashlib.sha256(mp4.read_bytes()).hexdigest()
    sha_match = (sha_now == m["sha256"])
    r = p198_runs[vid]
    calls = r.get("delta_calls") or []
    first_call = calls[0] if calls else {}
    low_first = first_call.get("low", 0)
    high_first = first_call.get("high", 0)
    has_usage = all(bool(c.get("usage")) for c in calls)
    has_raw = all(bool(c.get("raw_answer")) for c in calls)
    has_elapsed = all("elapsed_sec" in c for c in calls)
    tot_tok = sum((c.get("usage") or {}).get("total_tokens", 0) for c in calls)
    # 检查 P198 中该题之前是否已有同题另一视频写入错题库（影响 B 组历史记忆）
    sb = r.get("stats_before") or {}
    sa = r.get("stats_after") or {}
    print(
        f"{vid:6s} | sha_ok={sha_match} ({sha_now[:10]}) | dur={m['duration']:2d}s | {m['mode']:12s} "
        f"| wrong={p['expected_wrong_slots']} | http={r.get('http_status')} | calls={len(calls)} "
        f"| call1(L={low_first},H={high_first}) | usage={has_usage} raw={has_raw} t={has_elapsed} "
        f"| tok={tot_tok:6d} | e2e={r.get('chat_sec')}s | up={r.get('upload_sec')}s "
        f"| stats_before(q={sb.get('questions')},att={sb.get('attempts')})"
    )
