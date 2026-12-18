"""深度核对 A/B 两组 8 段视频的原始模型回复、逐空原答保真、Python缩进、502原因及误判根因。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "benchmark_video_fill"
AB_DIR = BASE / "ab_detail"
GT = {p["id"]: p for p in json.loads((BASE / "ground_truth" / "problems.json").read_text("utf-8"))}
A_RUNS = {r["vid"]: r for r in json.loads((BASE / "results" / "video_e2e_20runs.json").read_text("utf-8"))}
B_RUNS = {r["vid"]: r for r in json.loads((AB_DIR / "results" / "b_group_e2e_8runs.json").read_text("utf-8"))}

VIDS = ["C01_A", "C02_A", "C03_B", "C04_B", "PY01_A", "PY03_B", "PY04_A", "PY05_A"]


def parse_json_loose(s: str):
    try:
        return json.loads(s, strict=False)
    except Exception as exc:
        return {"_parse_error": str(exc), "_raw_head": s[:300], "_raw_tail": s[-250:]}


for vid in VIDS:
    pid = vid.split("_")[0]
    gt = GT[pid]
    print("=" * 90)
    print(f"VIDEO: {vid} | lang={gt['language']} | exp_wrong={gt['expected_wrong_slots']}")
    print("GT student_answers:", gt["student_answers"])
    print("GT correct_answers:", gt["correct_answers"])
    for grp, src in [("A", A_RUNS[vid]), ("B", B_RUNS[vid])]:
        print(f"--- {grp}组 (HTTP={src['http_status']}, calls={len(src.get('delta_calls') or [])}) ---")
        for i, c in enumerate(src.get("delta_calls") or [], 1):
            role = c.get("call_role", f"call{i}")
            raw = c.get("raw_answer", "")
            obj = parse_json_loose(raw)
            if "_parse_error" in obj:
                print(f"  call#{i} ({role}, L={c.get('low')}, H={c.get('high')}): JSON PARSE ERR: {obj['_parse_error']}")
                print(f"    head: {obj['_raw_head']!r}")
                print(f"    tail: {obj['_raw_tail']!r}")
            else:
                fill = obj.get("fill")
                if isinstance(fill, str):
                    fill = parse_json_loose(fill)
                ans = fill.get("answers") if isinstance(fill, dict) else None
                refs = fill.get("references") if isinstance(fill, dict) else None
                unc = fill.get("uncertain") if isinstance(fill, dict) else None
                lang_det = fill.get("language") if isinstance(fill, dict) else None
                tpl = fill.get("template") if isinstance(fill, dict) else None
                if isinstance(tpl, list):
                    tpl_s = "\n".join(str(x) for x in tpl)
                else:
                    tpl_s = str(tpl or "")
                # 检查 PY03 第5空缩进
                py03_indent = ""
                if pid == "PY03":
                    for line in tpl_s.splitlines():
                        if "other" in line or "[5]" in line or "___5___" in line:
                            py03_indent += f" | tpl_line={line!r}"
                reply_head = str(obj.get("reply") or "")[:120].replace("\n", "\\n")
                print(f"  call#{i} ({role}, L={c.get('low')}, H={c.get('high')}, tok={(c.get('usage') or {}).get('total_tokens')}): lang={lang_det} unc={unc}")
                print(f"    answers={ans}")
                print(f"    refs   ={refs}")
                if py03_indent:
                    print(f"    PY03_5 {py03_indent}")
                if i == 1 and len(src.get("delta_calls") or []) > 1:
                    print(f"    reply_head={reply_head!r}")
        # 打印最终落盘 blanks
        ls = (src.get("response") or {}).get("local_source") or {}
        frv = ls.get("fill_review_view") or {}
        blanks = (frv.get("evidence") or {}).get("blanks") or []
        if blanks:
            print("  FINAL blanks:")
            for b in blanks:
                print(f"    slot {b['id']}: cls={b.get('classification')} ans={b.get('answer')!r} ref={b.get('reference')!r}")
