"""离线专项测试执行器：复用 VisionSoul 现有 analyze_fill / extract_photo_fill / WASI 沙箱 / 隔离错题库。"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_analysis import analyze_fill, filled_source, template_blanks
from app.services.photo_fill import extract_photo_fill
from app.services.python_sandbox import PythonTest


def run_benchmark(limit_problems: int | None = None) -> dict:
    bench_dir = Path(__file__).resolve().parent
    attempts = json.loads((bench_dir / "attempts_120.json").read_text(encoding="utf-8"))
    problems = json.loads((bench_dir / "problems_40.json").read_text(encoding="utf-8"))

    if limit_problems is not None:
        keep_ids = {p["id"] for p in problems[:limit_problems]}
        problems = problems[:limit_problems]
        attempts = [a for a in attempts if a["problem_id"] in keep_ids]

    settings = get_settings()
    rows = []

    # 统计计数器
    total_attempts = len(attempts)
    template_parse_ok = 0
    original_preserved_ok = 0
    original_ran_ok = 0
    corrected_passed_ok = 0
    exact_match_ok = 0
    full_pass_ok = 0
    multi_blank_total = 0
    multi_blank_exact = 0
    mock_photo_extract_ok = 0

    total_expected_wrong = 0
    total_expected_right = 0
    total_located_tp = 0
    total_located_fp = 0
    total_missed_fn = 0
    total_candidate_on_wrong = 0
    total_unverified_on_wrong = 0

    by_category = defaultdict(lambda: {"total": 0, "full_pass": 0, "exact_match": 0})
    by_group = defaultdict(lambda: {"total": 0, "full_pass": 0, "exact_match": 0})
    by_error_type = defaultdict(lambda: {"total": 0, "full_pass": 0, "exact_match": 0})

    for idx, att in enumerate(attempts, 1):
        pid = att["problem_id"]
        aid = att["attempt_id"]
        cat = att["category"]
        grp = att["group"]
        template = att["template"]
        refs = {int(k): v for k, v in att["references"].items()}
        ans = {int(k): v for k, v in att["answers"].items()}
        expected_wrong = set(int(x) for x in att["wrong_slots"])
        expected_right = {1, 2, 3, 4, 5} - expected_wrong
        test = PythonTest(cases=[{"name": c["label"], "stdin": c["stdin"], "expected": c["expected"]} for c in att["cases"]])

        # 1. 模拟模型返回 [图片填空] 提取测试（明确标记为模拟数据）
        blanks_for_std = template_blanks(template, "c")
        std_src_for_mock, _ = filled_source(template, blanks_for_std, refs)
        mock_payload = {
            "version": 2,
            "language": "c",
            "template": template,
            "answers": att["answers"],
            "uncertain": [],
            "references": att["references"],
            "visible_ids": [1, 2, 3, 4, 5],
        }
        mock_reply = f"[图片填空]{json.dumps(mock_payload, ensure_ascii=False)}\n```c\n{std_src_for_mock}\n```\n"
        try:
            _, extracted, had_marker = extract_photo_fill(mock_reply)
            mock_extract_ok = bool(had_marker and extracted and extracted.language == "c" and len(extracted.answers) == 5 and not extracted.problem)
        except Exception:
            mock_extract_ok = False
        if mock_extract_ok:
            mock_photo_extract_ok += 1

        # 2. 直接模板离线验证（有参考答案条件下，0次模型调用）
        parse_ok = False
        preserved_ok = False
        orig_ran = False
        corr_pass = False
        located_wrong: set[int] = set()
        candidate_slots: set[int] = set()
        unverified_slots: set[int] = set()
        passed_slots: set[int] = set()
        error_msg = ""
        runs_count = 0

        try:
            blanks = template_blanks(template, "c")
            parse_ok = len(blanks) == 5 and [b.id for b in blanks] == [1, 2, 3, 4, 5]
            analysis = analyze_fill(
                settings=settings,
                language="c",
                template=template,
                answers=ans,
                references=refs,
                test=test,
                task=att["title"],
            )
            rep = analysis.report
            runs_count = len(rep.get("runs", []))
            orig_ran = analysis.original.status in {"passed", "failed", "mismatch", "limit", "ran"}
            # 检查原答是否被完整保留在 report/blanks 中
            rep_blanks = rep.get("blanks", [])
            preserved_ok = len(rep_blanks) == 5 and all(
                str(b.get("answer", "")).strip() == str(ans[int(b["id"])]).strip()
                for b in rep_blanks
            )

            for b in rep_blanks:
                bid = int(b["id"])
                cls = str(b.get("classification", ""))
                if cls == "located":
                    located_wrong.add(bid)
                elif cls == "candidate":
                    candidate_slots.add(bid)
                elif cls == "unverified":
                    unverified_slots.add(bid)
                elif cls == "matches":
                    passed_slots.add(bid)

            # 独立验证修正版是否通过标准样例
            std_code, _ = filled_source(template, blanks, refs)
            std_check = run_c_sandbox(settings, std_code, "c", test)
            corr_pass = std_check.status == "passed"
        except Exception as exc:
            error_msg = f"{type(exc).__name__}: {exc}"

        tp = located_wrong & expected_wrong
        fp = located_wrong & expected_right
        fn = expected_wrong - located_wrong
        cand_on_wrong = candidate_slots & expected_wrong
        unver_on_wrong = unverified_slots & expected_wrong

        exact = (located_wrong == expected_wrong) and (len(fp) == 0)
        full_pass = parse_ok and preserved_ok and orig_ran and exact and corr_pass

        if parse_ok:
            template_parse_ok += 1
        if preserved_ok:
            original_preserved_ok += 1
        if orig_ran:
            original_ran_ok += 1
        if corr_pass:
            corrected_passed_ok += 1
        if exact:
            exact_match_ok += 1
        if full_pass:
            full_pass_ok += 1
        if len(expected_wrong) >= 2:
            multi_blank_total += 1
            if exact:
                multi_blank_exact += 1

        total_expected_wrong += len(expected_wrong)
        total_expected_right += len(expected_right)
        total_located_tp += len(tp)
        total_located_fp += len(fp)
        total_missed_fn += len(fn)
        total_candidate_on_wrong += len(cand_on_wrong)
        total_unverified_on_wrong += len(unver_on_wrong)

        by_category[cat]["total"] += 1
        by_category[cat]["full_pass"] += int(full_pass)
        by_category[cat]["exact_match"] += int(exact)

        by_group[grp]["total"] += 1
        by_group[grp]["full_pass"] += int(full_pass)
        by_group[grp]["exact_match"] += int(exact)

        for et in set(att["error_types"]):
            by_error_type[et]["total"] += 1
            by_error_type[et]["full_pass"] += int(full_pass)
            by_error_type[et]["exact_match"] += int(exact)

        rows.append({
            "attempt_id": aid,
            "problem_id": pid,
            "category": cat,
            "group": grp,
            "expected_wrong": sorted(expected_wrong),
            "located_wrong": sorted(located_wrong),
            "candidate_slots": sorted(candidate_slots),
            "unverified_slots": sorted(unverified_slots),
            "false_positives": sorted(fp),
            "missed_wrong": sorted(fn),
            "parse_ok": parse_ok,
            "preserved_ok": preserved_ok,
            "orig_ran": orig_ran,
            "corr_pass": corr_pass,
            "exact_match": exact,
            "full_pass": full_pass,
            "mock_extract_ok": mock_extract_ok,
            "runs_count": runs_count,
            "error_types": att["error_types"],
            "error_msg": error_msg,
        })

        if idx % 15 == 0 or idx == total_attempts:
            print(f"[{idx}/{total_attempts}] exact={exact_match_ok}/{idx} full_pass={full_pass_ok}/{idx} fp={total_located_fp} fn={total_missed_fn}", flush=True)

    summary = {
        "mode": "offline_direct_template_with_references_0_llm_calls",
        "problems_count": len(problems),
        "attempts_count": total_attempts,
        "metrics": {
            "template_parse_rate": round(template_parse_ok / total_attempts, 4),
            "original_preserved_rate": round(original_preserved_ok / total_attempts, 4),
            "original_sandbox_run_rate": round(original_ran_ok / total_attempts, 4),
            "corrected_pass_rate": round(corrected_passed_ok / total_attempts, 4),
            "exact_wrong_set_match_rate": round(exact_match_ok / total_attempts, 4),
            "full_pass_rate": round(full_pass_ok / total_attempts, 4),
            "slot_wrong_recall": round(total_located_tp / max(1, total_expected_wrong), 4),
            "slot_right_false_positive_rate": round(total_located_fp / max(1, total_expected_right), 4),
            "multi_blank_exact_rate": round(multi_blank_exact / max(1, multi_blank_total), 4),
            "mock_photo_extract_rate": round(mock_photo_extract_ok / total_attempts, 4),
            "zero_llm_calls_rate": 1.0,
        },
        "counts": {
            "template_parse_ok": template_parse_ok,
            "original_preserved_ok": original_preserved_ok,
            "original_ran_ok": original_ran_ok,
            "corrected_passed_ok": corrected_passed_ok,
            "exact_match_ok": exact_match_ok,
            "full_pass_ok": full_pass_ok,
            "multi_blank_total": multi_blank_total,
            "multi_blank_exact": multi_blank_exact,
            "total_expected_wrong": total_expected_wrong,
            "total_expected_right": total_expected_right,
            "total_located_tp": total_located_tp,
            "total_located_fp": total_located_fp,
            "total_missed_fn": total_missed_fn,
            "total_candidate_on_wrong": total_candidate_on_wrong,
            "total_unverified_on_wrong": total_unverified_on_wrong,
        },
        "by_category": dict(by_category),
        "by_group": dict(by_group),
        "by_error_type": dict(by_error_type),
    }

    res_dir = bench_dir / "results"
    res_dir.mkdir(exist_ok=True)
    tag = f"pilot_{limit_problems}" if limit_problems else "full_40"
    (res_dir / f"offline_{tag}_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (res_dir / f"offline_{tag}_details.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    with (res_dir / f"offline_{tag}_attempts.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            r_csv = dict(r)
            for k in ("expected_wrong", "located_wrong", "candidate_slots", "unverified_slots", "false_positives", "missed_wrong", "error_types"):
                r_csv[k] = ";".join(str(x) for x in r_csv[k])
            writer.writerow(r_csv)

    print("\n=== SUMMARY ===")
    print(json.dumps(summary["metrics"], ensure_ascii=False, indent=2))
    print(json.dumps(summary["counts"], ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="Limit number of problems (e.g. 5 for pilot)")
    args = parser.parse_args()
    run_benchmark(args.limit)
