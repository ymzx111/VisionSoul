"""只读深度剖析 10 道 Python 摸底测试的存储回复、骨架转写、失败根因与桌面五页签数据。"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.photo_fill import extract_photo_fill, parse_photo_fill
from app.services.source_files import parse_generated_code_or_infer

RES_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_10runs.json"
GT_PATH = ROOT / "benchmark_python_fill" / "ground_truth" / "problems.json"
DB_PATH = ROOT / "backend" / "storage" / "test" / "p174" / "chat.sqlite3"
DIAG_OUT = ROOT / "benchmark_python_fill" / "results" / "deep_diagnosis.json"

runs = json.loads(RES_PATH.read_text(encoding="utf-8"))
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row

diag_records = []

for r in runs:
    pid = r["id"]
    gt = gts[pid]
    resp = r.get("response") or {}
    cid = resp.get("conversation_id")
    ls = resp.get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    fr = ls.get("fill_review")

    print(f"\n================ {pid} [{r['problem_type']}] ({r['style']}) HTTP={r['http_status']} ================")
    rec = {
        "id": pid,
        "problem_type": r["problem_type"],
        "style": r["style"],
        "http_status": r["http_status"],
        "calls": len(r["delta_calls"]),
        "total_sec": r["total_sec"],
        "usage": resp.get("usage"),
        "delta_calls": r["delta_calls"],
        "cid": cid,
    }
    if not cid:
        print("  ERROR:", resp)
        rec["error"] = resp
        diag_records.append(rec)
        continue

    rows = conn.execute(
        "SELECT id, role, content FROM messages WHERE conversation_id = ? ORDER BY id",
        (cid,),
    ).fetchall()
    assistant_msgs = [dict(row) for row in rows if row["role"] == "assistant"]
    if not assistant_msgs:
        print("  NO assistant msg in DB")
        diag_records.append(rec)
        continue

    msg = assistant_msgs[-1]
    txt = msg["content"]
    rec["msg_id"] = msg["id"]
    rec["reply_len"] = len(txt)

    # 提取 [图片填空] 原始 JSON
    raw_pf_line = None
    for line in txt.splitlines():
        if "[图片填空]" in line:
            raw_pf_line = line
            break
    rec["has_fill_tag"] = raw_pf_line is not None
    raw_pf_json = None
    if raw_pf_line:
        idx = raw_pf_line.find("{")
        if idx >= 0:
            try:
                raw_pf_json = json.loads(raw_pf_line[idx:])
            except Exception as exc:
                raw_pf_json = {"parse_error": str(exc), "raw": raw_pf_line[:400]}
    rec["raw_pf_json"] = raw_pf_json

    gen_res = parse_generated_code_or_infer(txt)
    filename, code = (gen_res[0], gen_res[1]) if gen_res else (None, None)
    rec["generated_lang"] = "python" if (filename and filename.endswith(".py")) else ("c" if (filename and filename.endswith(".c")) else None)
    rec["generated_filename"] = filename

    pf = None
    pf_err = None
    try:
        _, pf, _ = extract_photo_fill(txt)
    except Exception as exc:
        pf_err = f"{type(exc).__name__}: {exc}"
    rec["pf_err"] = pf_err
    if pf:
        rec["pf"] = {
            "kind": pf.kind,
            "blocked": pf.blocked,
            "missing": list(pf.missing),
            "uncertain": list(pf.uncertain),
            "note": pf.note,
            "answers": {str(k): v for k, v in pf.answers.items()},
            "references": {str(k): v for k, v in pf.references.items()},
            "template": pf.template,
        }
    else:
        rec["pf"] = None

    rec["python_check_status"] = pc.get("status")
    rec["python_check_detail"] = pc.get("detail")
    rec["fill_review"] = fr
    rec["fill_review_view_summary"] = frv.get("summary") if frv else None
    rec["fill_review_view_runs"] = [
        {"label": x.get("label"), "status": x.get("status"), "elapsed_ms": x.get("elapsed_ms")}
        for x in ((frv.get("evidence") or {}).get("runs") or [])
    ]
    rec["fill_review_view_cards"] = frv.get("cards") if frv else None
    rec["new_mistake_sids"] = r.get("new_mistake_sids")

    # 检查整题讲解段落
    explain_markers = ["一、", "二、", "三、", "四、", "样例推演"]
    rec["explain_markers_present"] = [m for m in explain_markers if m in txt]

    print(f"  msg_id={msg['id']} lang={rec['generated_lang']} file={rec['generated_filename']} pc={pc.get('status')}")
    print(f"  has_[图片填空]={rec['has_fill_tag']} explain_markers={rec['explain_markers_present']}")
    if isinstance(raw_pf_json, dict):
        print(f"  raw_pf keys={list(raw_pf_json.keys())} kind={raw_pf_json.get('kind')} missing={raw_pf_json.get('missing')} uncertain={raw_pf_json.get('uncertain')}")
        print(f"  raw_pf answers={raw_pf_json.get('answers')}")
        print(f"  raw_pf references={raw_pf_json.get('references')}")
        tpl = raw_pf_json.get("template") or ""
        print(f"  raw_pf template (first 5 lines)={tpl.splitlines()[:5]}")
    if pf:
        print(f"  parsed pf: kind={pf.kind} blocked={pf.blocked} note={pf.note!r}")
        print(f"  parsed pf answers={pf.answers}")
    else:
        print("  parsed pf: None")
    if fr:
        print(f"  fill_review={fr[:2]}")
    if frv:
        print(f"  frv_summary={frv.get('summary')!r}")
        print(f"  frv_runs={rec['fill_review_view_runs']}")
        for c in (frv.get("cards") or []):
            print(f"    card: {c}")

    diag_records.append(rec)

DIAG_OUT.write_text(json.dumps(diag_records, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nSaved deep diagnosis to {DIAG_OUT}")
