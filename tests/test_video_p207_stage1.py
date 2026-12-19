"""P207 第一阶段专项回归测试：自测预期独立核算与 C 视频骨架/参考绑定。"""
from __future__ import annotations

import json
import unittest

from app.services.photo_cases import review_integer_cases
from app.services.photo_fill import extract_photo_fill
from app.services.python_sandbox import CaseSpec, PythonTest
from app.services.videos import (
    _align_video_conditions,
    _suspect_video_slots,
    _video_transcript,
)


class Stage1ExpectationVerificationTests(unittest.TestCase):
    def test_video_metrics_do_not_override_photos_or_partial_predicates(self):
        for label, rule, video in [
            ("大于50的偶数个数", "大于50且为偶数", True),
            ("大于50个数", "大于50且为偶数", True),
            ("偶数个数", "只统计非负偶数", True),
            ("大于50个数", "统计大于50个数", False),
        ]:
            anchor = {"输入来源与字段":"n个整数", "计算与统计口径":rule}
            case = CaseSpec(name="组合", stdin="3\n51 52 60", expected=label+"：2")
            fence = chr(96)*3
            reply = fence+"visionsoul-cases\n"+json.dumps([case.model_dump()])+"\n"+fence
            _, test = review_integer_cases(reply, PythonTest(cases=[case]), anchor, video=video)
            self.assertEqual(test.cases[0].expected, case.expected)
            self.assertNotEqual(test.cases[0].expected_source, "local_verified")

    def test_list_filter_agg_corrects_missed_multiple_in_model_case(self):
        anchor = {
            "输入来源与字段": "标准输入，第一行整数n，第二行n个整数",
            "输入样例结构": "题干：第一行1个整数n，第二行n个空格分隔的整数",
            "异常与边界规则": "严格大于50，等于50不计；3的倍数包含负数和0（只要余数为0）",
            "计算与统计口径": "遍历列表nums，分别统计x>50个数并累加x%3==0的元素值",
            "输出格式要求": "屏幕两行：大于50个数与3的倍数之和",
        }
        test = PythonTest(
            cases=[
                CaseSpec(
                    name="边界与负数",
                    stdin="5\n50 51 3 0 -6",
                    expected="大于50个数：1\n3的倍数之和：-3",
                ),
                CaseSpec(
                    name="第二组",
                    stdin="4\n51 50 60 45\n",
                    expected="大于50个数: 2\n3的倍数之和: 105",
                ),
            ]
        )
        reply = (
            "```visionsoul-cases\n"
            + json.dumps([{"name": c.name, "stdin": c.stdin, "expected": c.expected} for c in test.cases], ensure_ascii=False)
            + "\n```\n"
        )
        new_reply, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "大于50个数：1\n3的倍数之和：48")
        self.assertEqual(new_test.cases[0].expected_source, "local_verified")
        self.assertEqual(new_test.cases[0].conflict_status, "corrected")
        self.assertEqual(new_test.cases[1].expected, "大于50个数: 2\n3的倍数之和: 156")
        self.assertIn("48", new_reply)
        self.assertIn("156", new_reply)

    def test_char_category_corrects_digit_count_error(self):
        anchor = {
            "输入来源与字段": "标准输入，单个不含空格的字符串",
            "输入样例结构": "题干：一行一个不含空格的字符串",
            "异常与边界规则": "仅统计英文字母与数字字符，包含'0'和'9'",
            "计算与统计口径": "遍历每个字符，分别统计大小写英文字母个数和字符'0'~'9'个数",
            "输出格式要求": "控制台逐行输出字母个数与数字个数",
        }
        test = PythonTest(
            cases=[CaseSpec(name="字母数字混合", stdin="aB3z09!", expected="字母个数：3\n数字个数：4\n")]
        )
        reply = '```visionsoul-cases\n[{"name":"字母数字混合","stdin":"aB3z09!","expected":"字母个数：3\\n数字个数：4\\n"}]\n```\n'
        _, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "字母个数：3\n数字个数：3\n")
        self.assertEqual(new_test.cases[0].expected_source, "local_verified")
        self.assertEqual(new_test.cases[0].conflict_status, "corrected")

    def test_sort_summary_verifies_expected_without_masking_buggy_solution(self):
        anchor = {
            "输入来源与字段": "标准输入，第一行整数n，第二行n个整数",
            "输入样例结构": "题干：第一行n，第二行n个整数",
            "异常与边界规则": "默认输入合法",
            "计算与统计口径": "冒泡排序按升序排列，输出最小值、最大值和升序序列",
            "输出格式要求": "三行控制台输出：最小值、最大值、升序序列",
        }
        test = PythonTest(
            cases=[CaseSpec(name="含负数与重复值", stdin="5\n3 -1 4 2 -1\n", expected="最小值: -1\n最大值: 4\n-1 -1 2 3 4\n")]
        )
        reply = '```visionsoul-cases\n[{"name":"含负数与重复值","stdin":"5\\n3 -1 4 2 -1\\n","expected":"最小值: -1\\n最大值: 4\\n-1 -1 2 3 4\\n"}]\n```\n'
        _, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "最小值: -1\n最大值: 4\n-1 -1 2 3 4\n")
        self.assertEqual(new_test.cases[0].expected_source, "local_verified")
        self.assertEqual(new_test.cases[0].conflict_status, "aligned")

    def test_list_filter_agg_allows_explicit_exclusion_phrase(self):
        anchor = {
            "输入来源与字段": "标准输入，第一行整数n，第二行n个空格分隔的整数",
            "输入样例结构": "题干：第一行整数n，第二行n个空格分隔的整数",
            "异常与边界规则": "严格大于50不含50，负数整除余数按Python取模",
            "计算与统计口径": "统计严格大于50的元素个数，累加所有3的倍数元素之和",
            "输出格式要求": "标准输出两行",
        }
        test = PythonTest(
            cases=[CaseSpec(name="正常", stdin="4\n50 51 60 -3\n", expected="大于50个数: 2\n3的倍数之和: 57")]
        )
        reply = '```visionsoul-cases\n[{"name":"正常","stdin":"4\\n50 51 60 -3\\n","expected":"大于50个数: 2\\n3的倍数之和: 57"}]\n```\n'
        _, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "大于50个数: 2\n3的倍数之和: 108")
        self.assertEqual(new_test.cases[0].expected_source, "local_verified")

    def test_char_category_allows_empty_line_case_when_contract_specifies(self):
        anchor = {
            "输入来源与字段": "标准输入，一行字符串",
            "输入样例结构": "题干：一行任意字符串",
            "异常与边界规则": "空行时三类计数均为0；按字符逐个分类",
            "计算与统计口径": "元音为a/e/i/o/u且不区分大小写；数字为'0'到'9'含两端；其余计入其他",
            "输出格式要求": "控制台依次输出元音、数字、其他三行",
        }
        test = PythonTest(
            cases=[
                CaseSpec(name="混合字符", stdin="AEi5z0", expected="元音: 2\n数字: 2\n其他: 2"),
                CaseSpec(name="空行", stdin="", expected="元音: 0\n数字: 0\n其他: 0"),
            ]
        )
        reply = '```visionsoul-cases\n[{"name":"混合字符","stdin":"AEi5z0","expected":"元音: 2\\n数字: 2\\n其他: 2"},{"name":"空行","stdin":"","expected":"元音: 0\\n数字: 0\\n其他: 0"}]\n```\n'
        _, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "元音: 3\n数字: 2\n其他: 1")
        self.assertEqual(new_test.cases[0].expected_source, "local_verified")
        self.assertEqual(new_test.cases[1].expected, "元音: 0\n数字: 0\n其他: 0")

    def test_trusted_problem_sample_is_never_overwritten(self):
        anchor = {
            "输入来源与字段": "标准输入，第一行整数n，第二行n个整数",
            "输入样例结构": "题干：n与n个整数",
            "异常与边界规则": "严格大于50",
            "计算与统计口径": "统计大于50个数和3的倍数之和",
            "输出格式要求": "两行输出",
        }
        test = PythonTest(
            cases=[CaseSpec(name="原题样例", stdin="3\n51 3 0", expected="大于50个数: 1\n3的倍数之和: 3")]
        )
        reply = '```visionsoul-cases\n[{"name":"原题样例","stdin":"3\\n51 3 0","expected":"大于50个数: 1\\n3的倍数之和: 3"}]\n```\n'
        _, new_test = review_integer_cases(reply, test, anchor, video=True)
        self.assertEqual(new_test.cases[0].expected, "大于50个数: 1\n3的倍数之和: 3")
        self.assertEqual(new_test.cases[0].expected_source, "problem_sample")
        self.assertEqual(new_test.cases[0].conflict_status, "sample_conflict")


class Stage1CVideoSkeletonTests(unittest.TestCase):
    def test_align_for_header_missing_step_clause(self):
        fill = {
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main() {\n"
                "    int n, i, a[50] = {0}, *p, sum = 0;\n"
                "    p = /*[1]*/;\n"
                "    for(i = 0; /*[2]*/){\n"
                "        sum += /*[3]*/;\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "answers": {"1": "a + 1", "2": "i < n", "3": "*p"},
            "references": {"1": "a", "2": "i < n; i++", "3": "*p"},
            "uncertain": [],
        }
        aligned = _align_video_conditions(fill)
        self.assertIn("for(i = 0; /*[2]*/; i++){", aligned["template"])
        self.assertEqual(aligned["answers"]["2"], "i < n")
        self.assertEqual(aligned["references"]["2"], "i < n")

    def test_align_for_header_missing_init_and_step_clauses(self):
        fill = {
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main() {\n"
                "    int n, i, a[50] = {0}, *p, sum = 0;\n"
                "    p = /*[1]*/;\n"
                "    for(/*[2]*/) {\n"
                "        sum += /*[3]*/;\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "answers": {"1": "a + 1", "2": "i < n", "3": "*p"},
            "references": {"1": "a", "2": "i = 0; i < n; i++", "3": "*p"},
            "uncertain": [],
        }
        aligned = _align_video_conditions(fill)
        self.assertIn("for(i = 0; /*[2]*/; i++) {", aligned["template"])
        self.assertEqual(aligned["answers"]["2"], "i < n")
        self.assertEqual(aligned["references"]["2"], "i < n")

    def test_align_duplicated_condition_suffix_and_assign_prefix(self):
        delivered_reply = (
            "[语言: C语言]\n[文件名: main.c]\n```c\n"
            "#include <stdio.h>\nint main() {\n"
            "    int n, i, a[50], *p, even_cnt = 0;\n"
            "    p = a;\n"
            "    for(i = 0; i < n; i++) {\n"
            "        if(*p % 2 == 0) { even_cnt++; }\n"
            "        p++;\n"
            "    }\n"
            "    return 0;\n}\n```\n"
        )
        fill = {
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main() {\n"
                "    int n, i, a[50], *p, even_cnt = 0;\n"
                "    p = a /*[1]*/; // 填空题①\n"
                "    for(i = 0; i < n; i++) {\n"
                "        if(/*[2]*/ == 1) { even_cnt++; } // 填空题②\n"
                "        p++;\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "answers": {"1": "+ 1", "2": "*p % 2 == 1"},
            "references": {"1": "a", "2": "*p % 2 == 0"},
            "uncertain": [],
        }
        aligned = _align_video_conditions(fill, delivered_reply)
        self.assertIn("p = /*[1]*/;", aligned["template"])
        self.assertEqual(aligned["answers"]["1"], "a + 1")
        self.assertIn("if(/*[2]*/)", aligned["template"])
        self.assertNotIn("== 1)", aligned["template"])

    def test_c_end_label_slot_mismatch_marks_uncertain(self):
        fill = {
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main() {\n"
                "    int l, r, n = 5;\n"
                "    l = /*[1]*/; r = /*[2]*/; // 填空题①\n"
                "    while(/*[3]*/) { // 填空题②\n"
                "        l++;\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "answers": {"1": "0", "2": "n - 1", "3": "l > r"},
            "references": {"1": "0", "2": "n - 1", "3": "l < r"},
            "uncertain": [],
        }
        out = _video_transcript(fill, "共 5 处填空", [])
        self.assertTrue({1, 2, 3}.issubset(set(out["uncertain"])))

    def test_c_unslotted_end_label_template_routes_to_raw_source_and_flags_literal_lhs(self):
        fill = {
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main() {\n"
                "    int n = 5, l, r;\n"
                "    1 = 0; // 填空题①\n"
                "    while(l > r) { // 填空题②\n"
                "        r++; // 填空题③\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "answers": {"1": "1 = 0", "2": "while(l > r)", "3": "r++"},
            "references": {"1": "l = 0;", "2": "while(l < r) {", "3": "r--;"},
            "uncertain": [],
        }
        out = _video_transcript(fill, "3 处填空", [])
        self.assertIn("raw_source", out)
        self.assertNotIn("template", out)
        reply = (
            "[图片填空]" + json.dumps(out, ensure_ascii=False) + "\n"
            "[语言: C语言]\n[文件名: main.c]\n```c\n"
            "#include <stdio.h>\nint main() {\n"
            "    int n = 5, l, r;\n"
            "    l = 0;\n"
            "    while(l < r) {\n"
            "        r--;\n"
            "    }\n"
            "    return 0;\n}\n```\n"
        )
        _, draft, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(draft)
        self.assertIn(1, _suspect_video_slots(draft))


if __name__ == "__main__":
    unittest.main()
