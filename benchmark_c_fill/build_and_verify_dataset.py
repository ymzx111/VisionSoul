"""合并40道标准C填空题与120组模拟作答，并用本机WASI沙箱校验全部40道标准源码。"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.config import get_settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_analysis import filled_source, template_blanks
from app.services.python_sandbox import PythonTest
from problems_part1 import PROBLEMS_PART1
from problems_part2 import PROBLEMS_PART2


def main() -> None:
    problems = PROBLEMS_PART1 + PROBLEMS_PART2
    assert len(problems) == 40, f"Expected 40 problems, got {len(problems)}"

    cat_counts = Counter(p["category"] for p in problems)
    expected_cats = {
        "数组与遍历": 6,
        "指针与地址": 6,
        "循环与条件判断": 6,
        "函数与递归": 4,
        "字符串与字符处理": 5,
        "排序与查找": 5,
        "数学计算与统计": 4,
        "综合编程题": 4,
    }
    assert dict(cat_counts) == expected_cats, f"Category mismatch: {dict(cat_counts)}"

    settings = get_settings()
    out_dir = Path(__file__).resolve().parent
    problems_out = []
    attempts_out = []
    std_passed = 0
    std_failed = []
    total_wrong_slots = 0
    total_right_slots = 0

    for p in problems:
        blanks = template_blanks(p["template"], "c")
        assert len(blanks) == 5, f"{p['id']} blanks != 5"
        refs = {int(k): v for k, v in p["references"].items()}
        std_code, _ = filled_source(p["template"], blanks, refs)
        test = PythonTest(cases=[{"name": c["label"], "stdin": c["stdin"], "expected": c["expected"]} for c in p["cases"]])
        check = run_c_sandbox(settings, std_code, "c", test)
        if check.status == "passed":
            std_passed += 1
        else:
            std_failed.append({"id": p["id"], "status": check.status, "phase": check.phase, "stderr": check.stderr, "summary": check.summary})

        problems_out.append({
            "id": p["id"],
            "category": p["category"],
            "title": p["title"],
            "template": p["template"],
            "references": p["references"],
            "standard_source": std_code,
            "cases": p["cases"],
            "standard_sandbox_status": check.status,
        })

        for att in p["attempts"]:
            answers = dict(p["references"])
            for k, v in att["overrides"].items():
                answers[str(k)] = v
            wrong_slots = sorted(int(x) for x in att["wrong_slots"])
            expected_wrong_count = {"A": 1, "B": 2, "C": 3}[att["group"]]
            assert len(wrong_slots) == expected_wrong_count, f"{p['id']}-{att['group']} wrong count mismatch"
            total_wrong_slots += len(wrong_slots)
            total_right_slots += 5 - len(wrong_slots)
            attempts_out.append({
                "attempt_id": f"{p['id']}-{att['group']}",
                "problem_id": p["id"],
                "category": p["category"],
                "title": p["title"],
                "group": att["group"],
                "template": p["template"],
                "references": p["references"],
                "answers": answers,
                "wrong_slots": wrong_slots,
                "error_types": att["error_types"],
                "reasons": att["reasons"],
                "minimal_fix": att["minimal_fix"],
                "exposing_case": att["exposing_case"],
                "cases": p["cases"],
            })

    (out_dir / "problems_40.json").write_text(json.dumps(problems_out, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "attempts_120.json").write_text(json.dumps(attempts_out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Problems: {len(problems_out)}, Attempts: {len(attempts_out)}")
    print(f"Slots: total={total_wrong_slots + total_right_slots}, wrong={total_wrong_slots}, right={total_right_slots}")
    print(f"Standard source WASI sandbox passed: {std_passed}/{len(problems_out)}")
    if std_failed:
        print("FAILED STANDARD SOURCES:")
        for item in std_failed:
            print(json.dumps(item, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
