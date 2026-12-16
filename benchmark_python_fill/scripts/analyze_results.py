"""深度分析 10 道 Python 摸底测试结果（零新增模型调用，仅本地只读分析 + 18769 手动试跑接口抽查）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.photo_fill import parse_photo_fill

RES_PATH = ROOT / "benchmark_python_fill" / "results" / "python_e2e_10runs.json"
GT_PATH = ROOT / "benchmark_python_fill" / "ground_truth" / "problems.json"

runs = json.loads(RES_PATH.read_text(encoding="utf-8"))
gts = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}

print("================ 10 题逐题诊断明细 ================")
for r in runs:
    pid = r["id"]
    gt = gts[pid]
    resp = r.get("response") or {}
    ls = resp.get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    fr = ls.get("fill_review")
    reply = resp.get("answer") or resp.get("reply") or ""
    if not reply and isinstance(resp.get("detail"), str):
        reply = f"HTTP_DETAIL: {resp.get('detail')}"
    elif not reply and resp.get("detail"):
        reply = f"HTTP_DETAIL: {json.dumps(resp.get('detail'), ensure_ascii=False)}"

    print(f"\n--- {pid} [{r['problem_type']}] ({r['style']}) HTTP={r['http_status']} calls={len(r['delta_calls'])} total={r['total_sec']}s ---")
    if r["http_status"] != 200:
        print(f"  ERROR: {reply[:400]}")
        print(f"  delta_calls: {r['delta_calls']}")
        continue

    usage = resp.get("usage") or {}
    print(f"  usage: prompt={usage.get('prompt_tokens')} completion={usage.get('completion_tokens')} total={usage.get('total_tokens')} cache_hit={usage.get('prompt_cache_hit_tokens')} cache_miss={usage.get('prompt_cache_miss_tokens')}")
    print(f"  delta_calls: {[(c.get('low'), c.get('high'), c.get('tokens')) for c in r['delta_calls']]}")
    print(f"  local_source: status={ls.get('status')} ide={ls.get('ide')} path={ls.get('path')} desktop_opened={ls.get('desktop_result_opened')} sandbox_run_id={ls.get('sandbox_run_id')}")
    print(f"  python_check: status={pc.get('status')} detail={pc.get('detail')} case_count={len(pc.get('case_results') or [])}")
    for cr in (pc.get("case_results") or []):
        print(f"    case[{cr.get('name')}]: status={cr.get('status')} src={cr.get('expected_source')} conflict={cr.get('conflict_status')} in={cr.get('stdin')!r} exp={cr.get('expected')!r} out={cr.get('stdout')!r}")

    # 检查 [图片填空] 与 parse_photo_fill
    has_fill_tag = "[图片填空]" in reply
    print(f"  has_[图片填空]={has_fill_tag} has_fill_review={bool(fr)} has_fill_review_view={bool(frv)}")
    if fr:
        print(f"  fill_review_notices: {fr}")
    if has_fill_tag:
        pf = parse_photo_fill(reply, "python", None)
        if pf:
            print(f"  parse_photo_fill: kind={pf.kind} blocked={pf.blocked} missing={pf.missing} uncertain={pf.uncertain} note={pf.note}")
            print(f"    answers={pf.answers}")
            print(f"    references={pf.references}")
            print(f"    template_preview={pf.template[:220]!r}")
        else:
            # 打印原始 [图片填空] 行
            for line in reply.splitlines():
                if "[图片填空]" in line:
                    print(f"  parse_photo_fill returned None! raw line: {line[:300]}")
                    break

    if frv:
        ev = frv.get("evidence") or {}
        print(f"  fill_review_view: summary={frv.get('summary')!r}")
        print(f"    runs={[(x.get('label'), x.get('status'), x.get('elapsed_ms')) for x in (ev.get('runs') or [])]}")
        for c in (frv.get("cards") or []):
            print(f"    card slot={c.get('slot')} verdict={c.get('verdict')} status={c.get('status')} ans={c.get('answer')!r} rep={c.get('replacement')!r}")

    # 检查 reply 中是否包含整题讲解四段结构
    has_explain_sections = all(k in reply for k in ["一、", "二、", "三、"]) or ("核心逻辑" in reply or "样例推演" in reply or "逐块" in reply)
    print(f"  reply_len={len(reply)} has_explain_sections={has_explain_sections}")

print("\n================ 抽查手动试跑接口 (/api/chat/sandbox-runs) ================")
with httpx.Client(timeout=30.0) as client:
    for pid in ["P02", "P08", "P09", "P10"]:
        r = next(x for x in runs if x["id"] == pid)
        ls = (r.get("response") or {}).get("local_source") or {}
        run_id = ls.get("sandbox_run_id") or ls.get("python_run_id")
        gt = gts[pid]
        if not run_id:
            print(f"  {pid}: 无 sandbox_run_id，跳过")
            continue
        tc = gt["test_cases"][0]
        res = client.post(
            "http://127.0.0.1:18769/api/chat/sandbox-runs",
            headers={"Origin": "http://127.0.0.1:18769"},
            json={"run_id": run_id, "stdin": tc["stdin"]},
        )
        print(f"  {pid} rerun HTTP={res.status_code}: {res.text[:260]}")
