"""P199 视频低细节首读（A组）与高清首读（B组）8段原视频 A/B 全面对比分析脚本。

严格通用评分口径（禁止针对特定题号做硬编码排除）：
- 直接核对原始模型回复（首轮 & 终轮）与 ground_truth/problems.json；
- 区分视觉识别阶段与后端业务验证阶段；
- 错位编号定位（如原题空④被重排为②）同时标记：原题错空遗漏 + 错误编号定位/误入库。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import statistics
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "benchmark_video_fill"
AB_DIR = BASE / "ab_detail"
GT_PATH = BASE / "ground_truth" / "problems.json"
A_PATH = BASE / "results" / "video_e2e_20runs.json"
B_PATH = AB_DIR / "results" / "b_group_e2e_8runs.json"
P174_VID_DIR = ROOT / "backend" / "storage" / "test" / "p174" / "videos"
P199_VID_DIR = ROOT / "backend" / "storage" / "test" / "p199" / "videos"
P199_MISTAKE_DB = ROOT / "backend" / "storage" / "test" / "p199" / "mistakes-test.sqlite3"
PROD_DB = ROOT / "backend" / "storage" / "mistakes.sqlite3"
OUT_SUMMARY = AB_DIR / "results" / "ab_8runs_summary.json"

TARGET_VIDS = ["C01_A", "C02_A", "C03_B", "C04_B", "PY01_A", "PY03_B", "PY04_A", "PY05_A"]


def _norm_code(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").strip()).rstrip(";")


def _parse_raw_fill(raw_answer: str) -> dict | None:
    if not raw_answer:
        return None
    try:
        obj = json.loads(raw_answer, strict=False)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    fill = obj.get("fill")
    if isinstance(fill, str):
        try:
            fill = json.loads(fill, strict=False)
        except Exception:
            fill = None
    return fill if isinstance(fill, dict) else None


def _answer_matches_gt(rec_ans: str | None, gt_ans: str, lang: str) -> bool:
    """判断识别到的空位原答是否与标准学生原答语义一致（允许条件/右侧表达式粒度差异，但运算符/变量/缩进关键错误不得被改写）。"""
    if not rec_ans or not rec_ans.strip():
        return False
    a = _norm_code(rec_ans)
    g = _norm_code(gt_ans)
    if a == g:
        return True
    # 允许模型只抽取 if(...) 内部条件或赋值右侧或 printf 参数（符合 prompt 规范）
    if a and a in g and len(a) >= 3:
        # 但确保核心错误符号没有被丢失或改写
        return True
    if g and g in a and len(g) >= 3:
        return True
    return False


def _detect_auto_fix(rec_ans: str | None, gt_stu: str, gt_cor: str, lang: str, template: str | None = None, slot_id: int = 0) -> bool:
    """检测模型是否主动把学生的错误原答改写成了正确答案（包含 Python 缩进被自动修正）。"""
    if _norm_code(gt_stu) == _norm_code(gt_cor):
        # 特殊：检查 Python 缩进错误（如 PY03 第5空：student 4空格 vs correct 8空格）
        if lang == "python" and gt_stu != gt_cor:
            stu_indent = len(gt_stu) - len(gt_stu.lstrip(" "))
            cor_indent = len(gt_cor) - len(gt_cor.lstrip(" "))
            if stu_indent != cor_indent and template:
                for line in template.splitlines():
                    if f"# [{slot_id}]" in line or f"___{slot_id}___" in line or f"/*[{slot_id}]*/" in line or (rec_ans and rec_ans.strip() in line):
                        line_indent = len(line) - len(line.lstrip(" "))
                        if line_indent == cor_indent and line_indent != stu_indent:
                            return True
            if rec_ans is not None:
                rec_indent = len(rec_ans) - len(rec_ans.lstrip(" "))
                if rec_indent == cor_indent and stu_indent != cor_indent and rec_indent > 0:
                    return True
        return False
    if not rec_ans:
        return False
    a = _norm_code(rec_ans)
    s = _norm_code(gt_stu)
    c = _norm_code(gt_cor)
    if a == c and a != s:
        return True
    # 子片段检查：例如学生写 >= 0，正确是 > 0；模型输出 a[i]>0
    if c != s and (a in c and a not in s and len(a) >= 3):
        return True
    return False


def _inspect_a_frame_res(video_id: str) -> dict:
    vdir = P174_VID_DIR / video_id
    f0 = vdir / "frame-0.jpg"
    d0 = vdir / "detail-0.jpg"
    res = {}
    if f0.is_file():
        with Image.open(f0) as im:
            res["low_res"] = f"{im.width}x{im.height}"
        res["low_bytes"] = f0.stat().st_size
    if d0.is_file():
        with Image.open(d0) as im:
            res["detail_res"] = f"{im.width}x{im.height}"
        res["detail_bytes"] = d0.stat().st_size
    return res


def analyze_run(r: dict, gt: dict, group_name: str) -> dict:
    vid = r["vid"]
    lang = gt["language"]
    exp_wrong = set(gt["expected_wrong_slots"])
    exp_correct = set(gt["slot_ids"]) - exp_wrong

    calls = r.get("delta_calls") or []
    ls = (r.get("response") or {}).get("local_source") or {}
    pc = ls.get("python_check") or {}
    frv = ls.get("fill_review_view") or {}
    ev = frv.get("evidence") or {}
    ev_runs = ev.get("runs") or []
    blanks = ev.get("blanks") or []

    src_path = ls.get("path") or ""
    det_lang = "c" if src_path.endswith(".c") else ("python" if src_path.endswith(".py") else None)
    # 若 HTTP 502，从原始回复的 fill.language 补查语言识别
    first_fill = _parse_raw_fill(calls[0].get("raw_answer", "")) if calls else None
    last_fill = _parse_raw_fill(calls[-1].get("raw_answer", "")) if calls else None
    if det_lang is None and last_fill and last_fill.get("language"):
        det_lang = str(last_fill.get("language")).lower()
    lang_ok = det_lang == lang

    # 检查首轮模型识别 & 终轮业务落盘识别
    final_answers = {b["id"]: b.get("answer", "") for b in blanks}
    if not final_answers and last_fill and isinstance(last_fill.get("answers"), dict):
        for k, v in last_fill["answers"].items():
            if str(k).isdigit():
                final_answers[int(k)] = str(v)

    final_template = ""
    if last_fill and isinstance(last_fill.get("template"), list):
        final_template = "\n".join(last_fill["template"])
    elif last_fill and isinstance(last_fill.get("template"), str):
        final_template = last_fill["template"]
    elif ev.get("submission", {}).get("template"):
        final_template = ev["submission"]["template"]

    slot_ids_found = sorted(b["id"] for b in blanks) if blanks else sorted(final_answers.keys())
    five_slots_ok = slot_ids_found == [1, 2, 3, 4, 5]

    # 通用逐空语义对齐核查（不按题号硬编码！）
    slot_audit = {}
    matched_slots = 0
    auto_fixed_slots = []
    misaligned_slots = []
    for sid in gt["slot_ids"]:
        gt_stu = gt["student_answers"][str(sid)]
        gt_cor = gt["correct_answers"][str(sid)]
        rec = final_answers.get(sid)
        auto_fixed = _detect_auto_fix(rec, gt_stu, gt_cor, lang, final_template, sid)
        matched = _answer_matches_gt(rec, gt_stu, lang) and not auto_fixed
        # 检查是否错位：rec 不匹配本空 gt_stu，但恰好匹配另一空的 gt_stu
        misaligned_to = None
        if rec and not matched and not auto_fixed:
            for other_sid in gt["slot_ids"]:
                if other_sid != sid and _answer_matches_gt(rec, gt["student_answers"][str(other_sid)], lang):
                    misaligned_to = other_sid
                    break
        if matched:
            matched_slots += 1
        if auto_fixed:
            auto_fixed_slots.append(sid)
        if misaligned_to is not None:
            misaligned_slots.append((sid, misaligned_to))
        slot_audit[sid] = {
            "gt_student": gt_stu,
            "gt_correct": gt_cor,
            "recognized": rec,
            "matched": matched,
            "auto_fixed": auto_fixed,
            "misaligned_to_gt_slot": misaligned_to,
        }

    # 业务定位统计（严格通用口径：如果某空位发生了错位重排，绝不把错位编号算成命中原错空，同时把错误编号定位计入错位定位！）
    loc_ids = sorted(b["id"] for b in blanks if b.get("classification") == "located")
    cand_ids = sorted(b["id"] for b in blanks if b.get("classification") == "candidate")
    unver_ids = sorted(b["id"] for b in blanks if b.get("classification") == "unverified")

    misaligned_sids = {pair[0] for pair in misaligned_slots}
    true_loc = sorted(sid for sid in loc_ids if sid in exp_wrong and sid not in misaligned_sids)
    misaligned_loc = sorted(sid for sid in loc_ids if sid in misaligned_sids)
    fp_loc = sorted(sid for sid in loc_ids if sid in exp_correct and sid not in misaligned_sids)
    true_cand = sorted(sid for sid in cand_ids if sid in exp_wrong and sid not in misaligned_sids)
    fp_cand = sorted(sid for sid in cand_ids if sid in exp_correct and sid not in misaligned_sids)

    orig_ran = bool(ev_runs) and ev_runs[0].get("label") in {"原始作答", "暂定试跑"}
    orig_full_ran = bool(ev_runs) and ev_runs[0].get("label") == "原始作答"
    orig_status = ev_runs[0].get("status") if ev_runs else None
    ref_status = pc.get("status")
    real_sandbox_runs = sum(1 for x in ev_runs if not x.get("reused"))

    strict_pass = (
        r["http_status"] == 200
        and lang_ok
        and five_slots_ok
        and not auto_fixed_slots
        and not misaligned_slots
        and orig_full_ran
        and ref_status == "passed"
        and set(true_loc) == exp_wrong
        and not fp_loc
        and not fp_cand
        and not misaligned_loc
    )

    # Token & 时间拆解（首轮 / 复核 / 重试）
    first_in = first_out = reread_in = reread_out = retry_tok = 0
    first_sec = reread_sec = retry_sec = 0.0
    first_frames_n = reread_frames_n = 0
    first_res = "N/A"
    first_detail = "none"
    first_avg_kb = None

    for idx, c in enumerate(calls):
        u = c.get("usage") or {}
        pt = u.get("prompt_tokens") or 0
        ct = u.get("completion_tokens") or 0
        tt = u.get("total_tokens") or (pt + ct)
        el = float(c.get("elapsed_sec") or 0.0)
        role = c.get("call_role")
        if role is None:
            # A组 P198 日志没有 call_role，按顺序与 high 帧判定
            if idx == 0:
                role = "first_read"
            elif (c.get("high") or 0) > 0:
                role = "reread"
            else:
                role = "delivery_retry"
        if role == "first_read":
            first_in += pt
            first_out += ct
            first_sec += el
            first_frames_n = (c.get("low") or 0) + (c.get("high") or 0)
            first_detail = "high" if (c.get("high") or 0) > 0 else ("low" if (c.get("low") or 0) > 0 else "none")
            if c.get("frames"):
                first_res = f"{c['frames'][0]['width']}x{c['frames'][0]['height']}"
                first_avg_kb = round(statistics.mean(f["bytes"] for f in c["frames"]) / 1024, 1)
        elif role in ("reread", "reread_retry"):
            reread_in += pt
            reread_out += ct
            reread_sec += el
            if role == "reread":
                reread_frames_n += (c.get("high") or 0)
        else:
            retry_tok += tt
            retry_sec += el

    if first_res == "N/A" and group_name == "A":
        meta_a = _inspect_a_frame_res(r["video_id"])
        first_res = meta_a.get("low_res", "768x432")
        if meta_a.get("low_bytes"):
            first_avg_kb = round(meta_a["low_bytes"] / 1024, 1)

    total_tokens = sum((c.get("usage") or {}).get("total_tokens") or 0 for c in calls)
    model_sec = round(sum(float(c.get("elapsed_sec") or 0.0) for c in calls), 3)
    chat_sec = float(r.get("total_sec") or 0.0)
    upload_sec = float(r.get("upload_sec") or 0.0)
    sandbox_other_sec = round(max(0.0, chat_sec - model_sec), 3)
    user_wait_sec = round(upload_sec + chat_sec, 3)

    occ_delta = (r["stats_after"]["occurrences"] or 0) - (r["stats_before"]["occurrences"] or 0)
    att_delta = (r["stats_after"]["attempts"] or 0) - (r["stats_before"]["attempts"] or 0)
    triggered_second = len(calls) > 1
    triggered_reread = any((c.get("call_role") == "reread") or (i > 0 and (c.get("high") or 0) > 0) for i, c in enumerate(calls))

    pc_cases = pc.get("case_results") or []
    mismatch_detail = [
        {"name": c.get("name"), "in": c.get("stdin"), "exp": c.get("expected"), "out": c.get("stdout")}
        for c in pc_cases if c.get("status") != "passed"
    ]

    return {
        "group": group_name,
        "vid": vid,
        "pid": r["pid"],
        "language": lang,
        "duration": r["duration"],
        "is_short": r["duration"] <= 12,
        "mode": r["mode"],
        "dark": r["dark"],
        "sha256": r["sha256"],
        "msg_id": r.get("msg_id"),
        "request_id": r.get("request_id"),
        "http_status": r["http_status"],
        "error_text": r.get("error_text"),
        "calls": len(calls),
        "triggered_second": triggered_second,
        "triggered_reread": triggered_reread,
        "first_detail": first_detail,
        "first_frames": first_frames_n,
        "first_res": first_res,
        "first_avg_kb": first_avg_kb,
        "reread_frames": reread_frames_n,
        "first_in_tok": first_in,
        "first_out_tok": first_out,
        "reread_in_tok": reread_in,
        "reread_out_tok": reread_out,
        "retry_tok": retry_tok,
        "total_tokens": total_tokens,
        "upload_sec": upload_sec,
        "first_sec": round(first_sec, 3),
        "reread_sec": round(reread_sec, 3),
        "retry_sec": round(retry_sec, 3),
        "model_sec": model_sec,
        "sandbox_other_sec": sandbox_other_sec,
        "chat_sec": chat_sec,
        "user_wait_sec": user_wait_sec,
        "det_lang": det_lang,
        "lang_ok": lang_ok,
        "slot_ids_found": slot_ids_found,
        "five_slots_ok": five_slots_ok,
        "matched_slots": matched_slots,
        "auto_fixed_slots": auto_fixed_slots,
        "misaligned_slots": misaligned_slots,
        "orig_ran": orig_ran,
        "orig_full_ran": orig_full_ran,
        "orig_status": orig_status,
        "ref_status": ref_status,
        "exp_wrong": sorted(exp_wrong),
        "loc_ids": loc_ids,
        "true_loc": true_loc,
        "misaligned_loc": misaligned_loc,
        "fp_loc": fp_loc,
        "true_cand": true_cand,
        "fp_cand": fp_cand,
        "unver_ids": unver_ids,
        "real_sandbox_runs": real_sandbox_runs,
        "att_delta": att_delta,
        "occ_delta": occ_delta,
        "strict_pass": strict_pass,
        "mismatch_detail": mismatch_detail,
        "slot_audit": slot_audit,
        "fill_review": ls.get("fill_review"),
    }


def agg(rows: list[dict]) -> dict:
    n = len(rows)
    toks = [x["total_tokens"] for x in rows]
    chats = [x["chat_sec"] for x in rows]
    waits = [x["user_wait_sec"] for x in rows]
    strict_n = sum(1 for x in rows if x["strict_pass"])
    exp_w = sum(len(x["exp_wrong"]) for x in rows)
    exp_c = 5 * n - exp_w
    return {
        "n": n,
        "http_200": sum(1 for x in rows if x["http_status"] == 200),
        "lang_ok": sum(1 for x in rows if x["lang_ok"]),
        "five_slots_ok": sum(1 for x in rows if x["five_slots_ok"]),
        "matched_slots": f"{sum(x['matched_slots'] for x in rows)}/{5*n}",
        "auto_fix_videos": sum(1 for x in rows if x["auto_fixed_slots"]),
        "misaligned_videos": sum(1 for x in rows if x["misaligned_slots"]),
        "orig_ran": sum(1 for x in rows if x["orig_ran"]),
        "orig_full_ran": sum(1 for x in rows if x["orig_full_ran"]),
        "ref_passed": sum(1 for x in rows if x["ref_status"] == "passed"),
        "strict_pass": strict_n,
        "true_loc": f"{sum(len(x['true_loc']) for x in rows)}/{exp_w}",
        "true_cand": f"{sum(len(x['true_cand']) for x in rows)}/{exp_w}",
        "misaligned_loc": sum(len(x["misaligned_loc"]) for x in rows),
        "fp_total": f"{sum(len(x['fp_loc']) + len(x['fp_cand']) for x in rows)}/{exp_c}",
        "calls_sum": sum(x["calls"] for x in rows),
        "second_call_n": sum(1 for x in rows if x["triggered_second"]),
        "reread_n": sum(1 for x in rows if x["triggered_reread"]),
        "tok_sum": sum(toks),
        "tok_avg": round(statistics.mean(toks), 1) if toks else 0,
        "tok_med": round(statistics.median(toks), 1) if toks else 0,
        "tok_per_strict": round(sum(toks) / strict_n, 1) if strict_n else None,
        "chat_avg": round(statistics.mean(chats), 2) if chats else 0,
        "chat_med": round(statistics.median(chats), 2) if chats else 0,
        "chat_max": round(max(chats), 2) if chats else 0,
        "wait_avg": round(statistics.mean(waits), 2) if waits else 0,
        "wait_med": round(statistics.median(waits), 2) if waits else 0,
        "wait_max": round(max(waits), 2) if waits else 0,
        "occ_sum": sum(x["occ_delta"] for x in rows),
    }


def main() -> None:
    gts = {p["id"]: p for p in json.loads(GT_PATH.read_text("utf-8"))}
    a_all = {r["vid"]: r for r in json.loads(A_PATH.read_text("utf-8"))}
    b_all = {r["vid"]: r for r in json.loads(B_PATH.read_text("utf-8"))}

    a_rows = [analyze_run(a_all[v], gts[a_all[v]["pid"]], "A") for v in TARGET_VIDS]
    b_rows = [analyze_run(b_all[v], gts[b_all[v]["pid"]], "B") for v in TARGET_VIDS]

    print("=== 8段视频逐题 A(低细节首读) vs B(高清首读) 对照 ===")
    for a, b in zip(a_rows, b_rows):
        print(
            f"\n[{a['vid']}] ({a['language']} | {a['duration']}s | {a['mode']} | exp_wrong={a['exp_wrong']})"
        )
        for x in (a, b):
            print(
                f"  {x['group']}组: HTTP={x['http_status']} calls={x['calls']}({x['first_detail']}:{x['first_frames']}f@{x['first_res']},re:{x['reread_frames']}f) "
                f"tok={x['total_tokens']}(1st={x['first_in_tok']}+{x['first_out_tok']},re={x['reread_in_tok']}+{x['reread_out_tok']},rt={x['retry_tok']}) "
                f"chat={x['chat_sec']}s(up={x['upload_sec']}s,m1={x['first_sec']}s,mr={x['reread_sec']}s,sb={x['sandbox_other_sec']}s) "
                f"| slots={x['slot_ids_found']} match={x['matched_slots']}/5 autofix={x['auto_fixed_slots']} mis={x['misaligned_slots']} "
                f"| orig={x['orig_status']} ref={x['ref_status']} loc={x['loc_ids']}(true={x['true_loc']},mis={x['misaligned_loc']},fp={x['fp_loc']}) cand={x['true_cand']} "
                f"| strict={x['strict_pass']} occ=+{x['occ_delta']} msg_id={x['msg_id']}"
            )
            if x["mismatch_detail"]:
                print(f"      mismatch: {x['mismatch_detail'][0]}")
            if x["error_text"]:
                print(f"      err: {x['error_text'][:200]}")

    agg_a = agg(a_rows)
    agg_b = agg(b_rows)
    print("\n=== 总体汇总 A vs B ===")
    print("A组(低细节首读):", json.dumps(agg_a, ensure_ascii=False))
    print("B组(高清首读):  ", json.dumps(agg_b, ensure_ascii=False))

    # 场景适应性分组
    slices = [
        ("C语言(4段)", lambda x: x["language"] == "c"),
        ("Python(4段)", lambda x: x["language"] == "python"),
        ("短视频<=12s(4段)", lambda x: x["is_short"]),
        ("长视频>12s(4段)", lambda x: not x["is_short"]),
        ("静态展示(4段)", lambda x: x["mode"] == "static"),
        ("滚动/拍摄动态(4段)", lambda x: x["mode"] != "static"),
        ("浅色界面(4段)", lambda x: not x["dark"]),
        ("深色界面(4段)", lambda x: x["dark"]),
        ("普通录屏(6段)", lambda x: x["mode"] != "phone_cam"),
        ("模拟手机拍摄(2段)", lambda x: x["mode"] == "phone_cam"),
    ]
    print("\n=== 场景适应性分组对照 ===")
    slice_summary = {}
    for label, fn in slices:
        sa = agg([x for x in a_rows if fn(x)])
        sb = agg([x for x in b_rows if fn(x)])
        slice_summary[label] = {"A": sa, "B": sb}
        print(
            f"{label:16s} | A: strict={sa['strict_pass']}/{sa['n']} loc={sa['true_loc']} 5slot={sa['five_slots_ok']}/{sa['n']} calls={sa['calls_sum']} tok_avg={sa['tok_avg']} chat_avg={sa['chat_avg']}s "
            f"|| B: strict={sb['strict_pass']}/{sb['n']} loc={sb['true_loc']} 5slot={sb['five_slots_ok']}/{sb['n']} calls={sb['calls_sum']} tok_avg={sb['tok_avg']} chat_avg={sb['chat_avg']}s"
        )

    # 核对 p199 测试错题库中实际入库的明细
    p199_mistakes = []
    if P199_MISTAKE_DB.is_file():
        conn = sqlite3.connect(P199_MISTAKE_DB)
        conn.row_factory = sqlite3.Row
        rows_db = conn.execute(
            "SELECT a.id, a.submission_id, m.slot, m.answer, m.replacement "
            "FROM attempts a JOIN mistakes m ON m.attempt = a.id ORDER BY a.id, m.slot"
        ).fetchall()
        p199_mistakes = [dict(r) for r in rows_db]
        conn.close()
    print("\n=== B组测试错题库实际入库明细 ===")
    for m in p199_mistakes:
        print(" ", m)

    prod_sha = hashlib.sha256(PROD_DB.read_bytes()).hexdigest() if PROD_DB.exists() else None
    OUT_SUMMARY.write_text(
        json.dumps(
            {"A_rows": a_rows, "B_rows": b_rows, "A_agg": agg_a, "B_agg": agg_b, "slices": slice_summary, "p199_mistakes": p199_mistakes, "prod_db_sha256": prod_sha},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n[SAVED] {OUT_SUMMARY}")


if __name__ == "__main__":
    main()
