"""Python 第二阶段专项修复离线回归测试（骨架解析、缩进、粒度对齐、空白题、交付兼容）。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.fill_analysis import analyze_fill, filled_source, template_blanks
from app.services.local_ide import explanation_delivery_problem, explanation_retry, split_model_cases
from app.services.photo_fill import extract_photo_fill, parse_photo_fill, pending_review
from app.services.python_sandbox import CaseSpec, PythonTest
from app.services.source_files import validate_task_checklist


def _wrap_reply(fill_obj: dict, code: str, *, cases: list[dict] | None = None, evidence: str = "题干：输入整数") -> str:
    checklist = json.dumps(
        {
            "输入来源与字段": "标准输入整数",
            "字段分隔符": "换行",
            "输入样例结构": evidence,
            "异常与边界规则": "正整数",
            "计算与统计口径": "按题面统计",
            "输出格式要求": "按题面逐行输出",
        },
        ensure_ascii=False,
    )
    parts = [
        f"[题意核对] {checklist}",
        f"[图片填空]{json.dumps(fill_obj, ensure_ascii=False)}",
        "[文件名: main.py]",
        "```python",
        code.rstrip("\n"),
        "```",
    ]
    if cases is not None:
        parts.extend([
            "```visionsoul-cases",
            json.dumps(cases, ensure_ascii=False),
            "```",
        ])
    parts.extend([
        "一、核心思路\n按题意处理输入并输出结果。",
        "二、逐块源码定位\n主流程完成读入、计算与输出。",
        "三、样例推演\n代入样例逐步核对输出。",
        "四、易错点\n注意冒号、缩进与边界条件。",
    ])
    return "\n".join(parts)


class PythonFillStage2Tests(unittest.TestCase):
    def test_python_raw_source_five_slots_preserves_missing_colon_and_floor_div(self):
        raw_source = (
            "n = int(input())\n"
            "count = 0\n"
            "digit_sum = 0\n"
            "while n > 0  # 填空题①\n"
            "    d = n % 10  # 填空题②\n"
            "    digit_sum -= d  # 填空题③\n"
            "    count += 1  # 填空题④\n"
            "    n = n / 10  # 填空题⑤\n"
            "print(f\"位数: {count}\")\n"
            "print(f\"各位数字之和: {digit_sum}\")\n"
        )
        fill_obj = {
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2, 3, 4, 5],
            "anchors": {
                "1": {"line": 4, "text": "while n > 0  # 填空题①"},
                "2": {"line": 5, "text": "    d = n % 10  # 填空题②"},
                "3": {"line": 6, "text": "    digit_sum -= d  # 填空题③"},
                "4": {"line": 7, "text": "    count += 1  # 填空题④"},
                "5": {"line": 8, "text": "    n = n / 10  # 填空题⑤"},
            },
            "references": {
                "1": "while n > 0:",
                "2": "d = n % 10",
                "3": "digit_sum += d",
                "4": "count += 1",
                "5": "n = n // 10",
            },
        }
        fill = parse_photo_fill(json.dumps(fill_obj, ensure_ascii=False))
        self.assertEqual(fill.language, "python")
        self.assertEqual(fill.numbers, frozenset({1, 2, 3, 4, 5}))
        self.assertEqual(fill.answers[1], "while n > 0")
        self.assertEqual(fill.answers[3], "digit_sum -= d")
        self.assertEqual(fill.answers[5], "n = n / 10")
        self.assertEqual(fill.references[1], "while n > 0:")
        self.assertEqual(fill.references[5], "n = n // 10")
        # 还原后必须保留 4 空格缩进与 // 整除运算符
        rebuilt, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.references)
        self.assertIn("    d = n % 10\n", rebuilt)
        self.assertIn("    n = n // 10\n", rebuilt)

    def test_python_template_and_answers_with_repeated_token_and_colon_diff(self):
        # 复现 P02/P03：行尾标号 + answers 为重复片段或中英文冒号略有差异
        tpl = (
            "n = int(input())\n"
            "pass_cnt = 0  # 填空题①\n"
            "for i in range(1, n):  # 填空题②\n"
            "    if i % 2 = 0:  # 填空题③\n"
            "        pass_cnt += 1  # 填空题④\n"
            "print(f\"偶数个数: {pass_cnt}\")  # 填空题⑤\n"
        )
        fill_obj = {
            "version": 2,
            "language": "python",
            "template": tpl,
            "visible_ids": [1, 2, 3, 4, 5],
            "answers": {
                "1": "0",
                "2": "range(1, n)",
                "3": "=",
                "4": "pass_cnt += 1",
                "5": "print(f\"偶数个数：{pass_cnt}\")",
            },
            "references": {
                "1": "pass_cnt = 0",
                "2": "for i in range(1, n + 1):",
                "3": "if i % 2 == 0:",
                "4": "pass_cnt += 1",
                "5": "print(f\"偶数个数: {pass_cnt}\")",
            },
        }
        fill = parse_photo_fill(json.dumps(fill_obj, ensure_ascii=False))
        self.assertEqual(fill.numbers, frozenset({1, 2, 3, 4, 5}))
        self.assertEqual(fill.answers[1], "pass_cnt = 0")
        self.assertEqual(fill.answers[3], "if i % 2 = 0:")
        self.assertEqual(fill.answers[5], 'print(f"偶数个数: {pass_cnt}")')
        # 严禁拼出重复 if if 或重复赋值
        rebuilt, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.references)
        self.assertNotIn("if if", rebuilt)
        self.assertNotIn("for for", rebuilt)
        self.assertIn("for i in range(1, n + 1):", rebuilt)

    def test_python_fragment_answer_aligned_with_full_line_reference_p09(self):
        # 复现 P09：行内占位 + 片段原答 '==' vs 整行参考 'if n <= 1:'
        fill_obj = {
            "version": 2,
            "language": "python",
            "template": (
                "def fact(n):\n"
                "    if n ___1___ 1:\n"
                "        return ___2___\n"
                "    return ___3___\n"
                "n = int(input())\n"
                "ans = ___4___\n"
                "print(___5___)\n"
            ),
            "visible_ids": [1, 2, 3, 4, 5],
            "answers": {
                "1": "==",
                "2": "1",
                "3": "fact(n - 1)",
                "4": "fact(n)",
                "5": 'f"阶乘: {ans}"',
            },
            "references": {
                "1": "if n <= 1:",
                "2": "return 1",
                "3": "return n * fact(n - 1)",
                "4": "ans = fact(n)",
                "5": 'print(f"阶乘: {ans}")',
            },
        }
        code = (
            "def fact(n):  # 递归阶乘\n"
            "    if n <= 1:\n"
            "        return 1\n"
            "    return n * fact(n - 1)\n"
            "n = int(input())\n"
            "ans = fact(n)\n"
            "print(f\"阶乘: {ans}\")\n"
        )
        _, fill, detected = extract_photo_fill(_wrap_reply(fill_obj, code))
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.answers[1], "if n == 1:")
        self.assertEqual(fill.answers[3], "return fact(n - 1)")
        self.assertEqual(fill.references[1], "if n <= 1:")
        rebuilt_orig, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.answers)
        rebuilt_ref, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.references)
        self.assertIn("    if n == 1:\n", rebuilt_orig)
        self.assertIn("    return fact(n - 1)\n", rebuilt_orig)
        self.assertIn("    if n <= 1:\n", rebuilt_ref)
        self.assertIn("    return n * fact(n - 1)\n", rebuilt_ref)
        self.assertNotIn("if n if n", rebuilt_ref)
        self.assertNotIn("return return", rebuilt_ref)

    def test_python_indentation_error_preserved_and_aligned(self):
        # 复现 P07 空5：else 下的 other += 1 少缩进 4 格导致 IndentationError
        raw_source = (
            "s = input()\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if 'A' <= ch <= 'Z':  # 填空题①\n"
            "        pass\n"
            "    else:\n"
            "    other += 1  # 填空题②\n"
            "print(other)\n"
        )
        fill_obj = {
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"line": 4, "text": "    if 'A' <= ch <= 'Z':  # 填空题①"},
                "2": {"line": 7, "text": "    other += 1  # 填空题②"},
            },
            "references": {
                "1": "if 'A' <= ch <= 'Z':",
                "2": "        other += 1",
            },
        }
        code = (
            "s = input()  # 统计其他字符\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if 'A' <= ch <= 'Z':\n"
            "        pass\n"
            "    else:\n"
            "        other += 1\n"
            "print(other)\n"
        )
        _, fill, _ = extract_photo_fill(_wrap_reply(fill_obj, code))
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        rebuilt_orig, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.answers)
        rebuilt_ref, _ = filled_source(fill.template, template_blanks(fill.template, "python"), fill.references)
        self.assertIn("    else:\n    other += 1\n", rebuilt_orig)
        self.assertIn("    else:\n        other += 1\n", rebuilt_ref)

    def test_python_string_and_fstring_symbols_protected(self):
        raw_source = (
            "a = 7\n"
            "b = 2\n"
            "q = a // b  # 填空题①\n"
            "print(f\"# 填空题② // ___1___ = {q}\")  # 填空题②\n"
        )
        fill_obj = {
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"line": 3, "text": "q = a // b  # 填空题①"},
                "2": {"line": 4, "text": 'print(f"# 填空题② // ___1___ = {q}")  # 填空题②'},
            },
            "references": {
                "1": "q = a // b",
                "2": 'print(f"# 填空题② // ___1___ = {q}")',
            },
        }
        fill = parse_photo_fill(json.dumps(fill_obj, ensure_ascii=False))
        self.assertEqual(fill.numbers, frozenset({1, 2}))
        self.assertEqual(fill.answers[1], "q = a // b")
        self.assertEqual(fill.answers[2], 'print(f"# 填空题② // ___1___ = {q}")')

    def test_python_blank_fill_vs_legal_pass_statement(self):
        # 1) 全空白题应识别为待提供作答，不报原答转写待核对
        raw_blank = (
            "s = input().strip()\n"
            "left = 0\n"
            "________  # 填空题①\n"
            "is_pal = True\n"
            "________  # 填空题②\n"
            "    if s[left] != s[right]:\n"
            "        is_pal = False\n"
            "        break\n"
            "    left += 1\n"
            "    right -= 1\n"
            "print(\"YES\" if is_pal else \"NO\")\n"
        )
        fill_blank = {
            "version": 2,
            "language": "python",
            "raw_source": raw_blank,
            "visible_ids": [1, 2],
            "references": {"1": "right = len(s) - 1", "2": "while left < right:"},
        }
        # 修正版写法略不同（如多了一行打印或不同分支），空白题不应触发原答转写待核对
        code_blank = (
            "s = input().strip()  # 判断回文\n"
            "left, right = 0, len(s) - 1\n"
            "is_pal = True\n"
            "while left < right:\n"
            "    if s[left] != s[right]:\n"
            "        is_pal = False\n"
            "        break\n"
            "    left += 1\n"
            "    right -= 1\n"
            "print('YES' if is_pal else 'NO')\n"
        )
        _, parsed_blank, detected = extract_photo_fill(_wrap_reply(fill_blank, code_blank))
        self.assertTrue(detected)
        self.assertIsNotNone(parsed_blank)
        self.assertEqual(parsed_blank.answers, {})
        self.assertIsNone(parsed_blank.problem)
        self.assertEqual(pending_review(parsed_blank)[0][0], "待提供作答")

        # 2) 合法 pass 语句绝不能被误判为空白未填写
        raw_pass = (
            "x = int(input())\n"
            "if x > 0:\n"
            "    pass  # 填空题①\n"
            "print(x)\n"
        )
        fill_pass = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "python",
            "raw_source": raw_pass,
            "visible_ids": [1],
            "references": {"1": "x += 1"},
        }, ensure_ascii=False))
        self.assertEqual(fill_pass.answers.get(1), "pass")

    def test_python_partial_uncertain_keeps_clear_answers(self):
        raw_source = (
            "n = int(input())\n"
            "s = 0  # 填空题①\n"
            "for i in range(1, n):  # 填空题②\n"
            "    s += i\n"
            "print(s)\n"
        )
        fill_obj = {
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2],
            "uncertain": [2],
            "references": {"1": "s = 0", "2": "for i in range(1, n + 1):"},
        }
        fill = parse_photo_fill(json.dumps(fill_obj, ensure_ascii=False))
        self.assertEqual(fill.uncertain, frozenset({2}))
        self.assertEqual(fill.answers[1], "s = 0")

    def test_python_limit_probe_triggers_when_first_case_prints_and_second_limits(self):
        # 复现 P09：用例1(n=1)有输出且通过，用例2(n=0)无限递归超限无输出
        settings = get_settings()
        tpl = (
            "def fact(n):\n"
            "    ___1___\n"
            "        return 1\n"
            "    ___2___\n"
            "n = int(input())\n"
            "print(fact(n))\n"
        )
        test = PythonTest(cases=(
            CaseSpec(name="n=1", stdin="1\n", expected="1"),
            CaseSpec(name="n=0", stdin="0\n", expected="1"),
            CaseSpec(name="n=5", stdin="5\n", expected="120"),
        ))
        report = analyze_fill(
            settings,
            "python",
            tpl,
            {1: "if n == 1:", 2: "return fact(n - 1)"},
            {1: "if n <= 1:", 2: "return n * fact(n - 1)"},
            test,
            photo_lines=True,
        )
        by_id = {b["id"]: b for b in report.report["blanks"]}
        self.assertEqual(by_id[1]["attribution"], "located")
        self.assertGreater(len(report.report["runs"]), 1)

    def test_complete_problem_cases_compat_and_checklist_evidence_prefixes(self):
        # 1) 兼容 {"cases": [...]} 格式的 visionsoul-cases
        reply_wrapped = (
            "[文件名: main.py]\n```python\n# 矩形\na=int(input())\nprint(a)\n```\n"
            "```visionsoul-cases\n"
            '{"cases":[{"name":"t1","stdin":"5\\n","expected":"5"}]}\n'
            "```\n"
        )
        _, parsed_test = split_model_cases(reply_wrapped)
        self.assertEqual(len(parsed_test.cases), 1)
        self.assertEqual(parsed_test.cases[0].stdin, "5\n")

        # 2) 缺少输入自测样例时的重试提示明确包含 visionsoul-cases
        retry_msg = explanation_retry("缺少可运行的输入自测样例。")
        self.assertIn("visionsoul-cases", retry_msg)

        # 3) 兼容双图常见依据前缀（如 图1题干：... / 题图：...），仍拒绝无依据文本
        for valid_ev in ("图1题干：第一行n，第二行n个整数", "图片题干：两行正整数", "题图：每行一个整数", "根据题干：输入一行字符串"):
            txt = _wrap_reply({"language": "python", "template": "x = ___1___"}, "# 注释\nx = 1\n", evidence=valid_ev)
            self.assertIn("输入样例结构", validate_task_checklist(txt))
        with self.assertRaises(ValueError):
            validate_task_checklist(
                _wrap_reply({"language": "python", "template": "x = ___1___"}, "# 注释\nx = 1\n", evidence="随便猜的两行")
            )

    def test_c_raw_source_behavior_unchanged(self):
        raw_c = (
            "#include <stdio.h>\n"
            "int main() {\n"
            "    int n = 5;\n"
            "    if(n > 0) // 填空题①\n"
            "        printf(\"%d\\n\", n);\n"
            "    return 0;\n"
            "}\n"
        )
        fill = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "c",
            "raw_source": raw_c,
            "visible_ids": [1],
            "anchors": {"1": {"line": 4, "text": "    if(n > 0) // 填空题①"}},
            "references": {"1": "if(n >= 0)"},
        }, ensure_ascii=False))
        self.assertEqual(fill.language, "c")
        self.assertEqual(fill.answers[1], "if(n > 0)")
        self.assertEqual(fill.references[1], "if(n >= 0)")


if __name__ == "__main__":
    unittest.main()
