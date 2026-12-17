"""Python 第三阶段专项修复离线回归测试（缩进保真、多空联合回退与结果复用、C 主链路保护）。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.fill_analysis import analyze_fill, MAX_RUNS
from app.services.local_ide import split_model_cases
from app.services.photo_fill import extract_photo_fill, parse_photo_fill, verify_photo_fill
from app.services.python_sandbox import CaseSpec, PythonTest, run_python_sandbox


class PythonFillStage3Tests(unittest.TestCase):
    def test_p04_compile_plus_two_logic_blanks_all_located_within_5_runs(self):
        """离线复现 P04：空1缺冒号 + 空3(-=) + 空5(/)，复用修正版后总计 ≤5 次实测定位 [1,3,5]。"""
        settings = get_settings()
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
        fill = parse_photo_fill(json.dumps({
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
        }, ensure_ascii=False))
        corrected_code = (
            "n = int(input())\n"
            "count = 0\n"
            "digit_sum = 0\n"
            "while n > 0:\n"
            "    d = n % 10\n"
            "    digit_sum += d\n"
            "    count += 1\n"
            "    n = n // 10\n"
            "print(f\"位数: {count}\")\n"
            "print(f\"各位数字之和: {digit_sum}\")\n"
        )
        test = PythonTest(cases=(
            CaseSpec(name="两位数", stdin="89\n", expected="位数: 2\n各位数字之和: 17"),
            CaseSpec(name="四位数", stdin="2048\n", expected="位数: 4\n各位数字之和: 14"),
        ))
        corrected_check = run_python_sandbox(settings, corrected_code, test)
        self.assertEqual(corrected_check.status, "passed")

        # 计入外部修正版 1 次，analyze_fill 最多 4 次 → 总计 <= 5 次
        res = analyze_fill(
            settings, "python", fill.template, fill.answers, fill.references, test,
            max_runs=MAX_RUNS - 1, photo_lines=True,
            precomputed_corrected=(corrected_code, corrected_check),
        )
        # 实际新执行的沙箱次数 + 1（修正版） <= 5
        real_new_runs = sum(1 for r in res.report["runs"] if not r.get("reused"))
        self.assertLessEqual(real_new_runs + 1, MAX_RUNS)
        by_id = {b["id"]: b for b in res.report["blanks"]}
        self.assertEqual(by_id[1]["classification"], "located")
        self.assertEqual(by_id[3]["classification"], "located")
        self.assertEqual(by_id[5]["classification"], "located")
        self.assertNotIn(by_id[2]["classification"], {"located", "candidate"})
        self.assertNotIn(by_id[4]["classification"], {"located", "candidate"})

    def test_p06_three_coupled_blanks_all_located_within_5_runs(self):
        """离线复现 P06：冒泡排序 3 错耦合 [2,3,4]，复用修正版后总计 ≤5 次实测定位 [2,3,4]。"""
        settings = get_settings()
        raw_source = (
            "n = int(input())\n"
            "a = list(map(int, input().split()))\n"
            "for i in range(n - 1):  # 填空题①\n"
            "    for j in range(0, n - i):  # 填空题②\n"
            "        if a[j] < a[j + 1]:  # 填空题③\n"
            "            a[j], a[j + 1] = a[j + 1], a[j + 1]  # 填空题④\n"
            "print(\"升序结果:\", \" \".join(map(str, a)))\n"
            "print(f\"最大值: {a[n - 1]}\")  # 填空题⑤\n"
        )
        fill = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2, 3, 4, 5],
            "references": {
                "1": "for i in range(n - 1):",
                "2": "for j in range(0, n - 1 - i):",
                "3": "if a[j] > a[j + 1]:",
                "4": "a[j], a[j + 1] = a[j + 1], a[j]",
                "5": "print(f\"最大值: {a[n - 1]}\")",
            },
        }, ensure_ascii=False))
        corrected_code = (
            "n = int(input())\n"
            "a = list(map(int, input().split()))\n"
            "for i in range(n - 1):\n"
            "    for j in range(0, n - 1 - i):\n"
            "        if a[j] > a[j + 1]:\n"
            "            a[j], a[j + 1] = a[j + 1], a[j]\n"
            "print(\"升序结果:\", \" \".join(map(str, a)))\n"
            "print(f\"最大值: {a[n - 1]}\")\n"
        )
        test = PythonTest(cases=(
            CaseSpec(name="乱序", stdin="5\n9 2 7 1 5\n", expected="升序结果: 1 2 5 7 9\n最大值: 9"),
            CaseSpec(name="含负数", stdin="4\n3 -1 8 0\n", expected="升序结果: -1 0 3 8\n最大值: 8"),
        ))
        corrected_check = run_python_sandbox(settings, corrected_code, test)
        self.assertEqual(corrected_check.status, "passed")

        res = analyze_fill(
            settings, "python", fill.template, fill.answers, fill.references, test,
            max_runs=MAX_RUNS - 1, photo_lines=True,
            precomputed_corrected=(corrected_code, corrected_check),
        )
        real_new_runs = sum(1 for r in res.report["runs"] if not r.get("reused"))
        self.assertLessEqual(real_new_runs + 1, MAX_RUNS)
        by_id = {b["id"]: b for b in res.report["blanks"]}
        self.assertEqual(by_id[2]["classification"], "located")
        self.assertEqual(by_id[3]["classification"], "located")
        self.assertEqual(by_id[4]["classification"], "located")
        self.assertNotIn(by_id[1]["classification"], {"located", "candidate"})
        self.assertNotIn(by_id[5]["classification"], {"located", "candidate"})

    def test_p09_limit_plus_logic_both_located_within_5_runs(self):
        """离线复现 P09：空1无限递归超限 + 空3漏乘n，复用修正版后总计仅 4 次实测定位 [1,3]。"""
        settings = get_settings()
        raw_source = (
            "def fact(n):\n"
            "    if n == 1:  # 填空题①\n"
            "        return 1  # 填空题②\n"
            "    return fact(n - 1)  # 填空题③\n"
            "n = int(input())\n"
            "ans = fact(n)  # 填空题④\n"
            "print(f\"阶乘: {ans}\")  # 填空题⑤\n"
        )
        fill = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2, 3, 4, 5],
            "references": {
                "1": "if n <= 1:",
                "2": "return 1",
                "3": "return n * fact(n - 1)",
                "4": "ans = fact(n)",
                "5": "print(f\"阶乘: {ans}\")",
            },
        }, ensure_ascii=False))
        corrected_code = (
            "def fact(n):\n"
            "    if n <= 1:\n"
            "        return 1\n"
            "    return n * fact(n - 1)\n"
            "n = int(input())\n"
            "ans = fact(n)\n"
            "print(f\"阶乘: {ans}\")\n"
        )
        test = PythonTest(cases=(
            CaseSpec(name="n=1", stdin="1\n", expected="阶乘: 1"),
            CaseSpec(name="n=0", stdin="0\n", expected="阶乘: 1"),
            CaseSpec(name="n=5", stdin="5\n", expected="阶乘: 120"),
        ))
        corrected_check = run_python_sandbox(settings, corrected_code, test)
        self.assertEqual(corrected_check.status, "passed")

        res = analyze_fill(
            settings, "python", fill.template, fill.answers, fill.references, test,
            max_runs=MAX_RUNS - 1, photo_lines=True,
            precomputed_corrected=(corrected_code, corrected_check),
        )
        real_new_runs = sum(1 for r in res.report["runs"] if not r.get("reused"))
        self.assertLessEqual(real_new_runs + 1, MAX_RUNS)
        by_id = {b["id"]: b for b in res.report["blanks"]}
        self.assertEqual(by_id[1]["classification"], "located")
        self.assertEqual(by_id[3]["classification"], "located")
        self.assertNotIn(by_id[2]["classification"], {"located", "candidate"})

    def test_p07_indent_mismatch_between_raw_source_and_anchor_prefers_original_error(self):
        """若模型在 raw_source 顺手补齐了缩进，但 anchors 保留了与 else: 同级的错误缩进，应保留错误缩进而非静默判对。"""
        raw_source = (
            "s = input()\n"
            "other = 0\n"
            "for ch in s:\n"
            "    if 'A' <= ch <= 'Z':  # 填空题①\n"
            "        pass\n"
            "    else:\n"
            "        other += 1  # 填空题②\n"
            "print(other)\n"
        )
        fill = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"line": 4, "text": "    if 'A' <= ch <= 'Z':  # 填空题①"},
                # 锚点忠实记录了 4 格缩进（与 else: 同级）
                "2": {"line": 7, "text": "    other += 1  # 填空题②"},
            },
            "references": {
                "1": "if 'A' <= ch <= 'Z':",
                "2": "        other += 1",
            },
        }, ensure_ascii=False))
        # 应保留 4 格错误缩进进入原答，而不是被 8 格覆盖
        self.assertEqual(fill.answers[2], "    other += 1")
        self.assertEqual(fill.references[2], "        other += 1")

    def test_p07_indent_conflict_marks_uncertain_when_context_claims_indent_error(self):
        """若 contexts 明确指出某空缩进有误，但原答与参考缩进却完全一致，应标为 uncertain 待核对而非判对。"""
        raw_source = (
            "for ch in input():\n"
            "    if ch.isdigit():\n"
            "        pass\n"
            "    else:\n"
            "        other += 1  # 填空题①\n"
        )
        fill = parse_photo_fill(json.dumps({
            "version": 2,
            "language": "python",
            "raw_source": raw_source,
            "visible_ids": [1],
            "anchors": {"1": {"line": 5, "text": "        other += 1  # 填空题①"}},
            "references": {"1": "other += 1"},
            "contexts": {"1": "这一行缺少缩进，与 else 同级会导致 IndentationError。"},
        }, ensure_ascii=False))
        self.assertIn(1, fill.uncertain)

    def test_c_protection_split_model_cases_no_silent_truncation_over_3(self):
        """P1 保护：split_model_cases 禁止静默截断超过 3 组的样例。"""
        reply = (
            "[文件名: main.c]\n```c\n// 注释\nint main(){return 0;}\n```\n"
            "```visionsoul-cases\n"
            '[{"name":"1","stdin":"1","expected":"1"},{"name":"2","stdin":"2","expected":"2"},'
            '{"name":"3","stdin":"3","expected":"3"},{"name":"4","stdin":"4","expected":"4"}]\n'
            "```\n"
        )
        _, parsed = split_model_cases(reply)
        self.assertEqual(len(parsed.cases), 0)

    def test_c_protection_blank_c_still_runs_skeleton_check(self):
        """P1 保护：C 空白填空题不绕过原有的骨架一致性校验。"""
        reply = (
            '[图片填空]{"language":"c","template":"int main(){/*[1]*/ return 0;}","answers":{},"references":{"1":"int x = 1;"}}\n'
            "[文件名: main.c]\n```c\n// 注释\nint main(){int y = 999; return 0;}\n```\n"
        )
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertEqual(fill.problem, "参考片段代入后与修正版的骨架语句不一致。")


if __name__ == "__main__":
    unittest.main()
