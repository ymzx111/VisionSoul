"""Offline regression tests for self-test expected-output accuracy, conflict protection, and WASI verifier."""
import json
from contextlib import closing
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings
from app.services.fill_presentation import compact_review
from app.services.local_ide import split_model_cases
from app.services.mistake_memory import collect_mistakes
from app.services.photo_cases import review_integer_cases, tag_case_sources
from app.services.photo_fill import PhotoFill, grounded_photo_reply, verify_photo_fill
from app.services.photo_verifier import run_verifier_for_cases, split_verifier_block
from app.services.python_sandbox import CaseResult, CaseSpec, PythonCheck, PythonTest
from app.services.source_files import parse_generated_code_or_infer


class FillExpectationAccuracyTests(unittest.TestCase):
    def test_leap_year_range_msg176_and_2000_boundary(self):
        cases = [
            CaseSpec(name="跨世纪与平年", stdin="1899 1901\n", expected="请输入起止年份： 闰年个数：1\n总天数：1096\n"),
            CaseSpec(name="整百年与闰年", stdin="2000 2001\n", expected="请输入起止年份： 闰年个数：1\n总天数：731\n"),
        ]
        reply = "```visionsoul-cases\n" + json.dumps([c.model_dump(exclude_none=True) for c in cases], ensure_ascii=False) + "\n```"
        anchor = {
            "输入来源与字段": "标准输入，起止年份 y1、y2（整数）",
            "计算与统计口径": "遍历 y1 到 y2，闰年加 1 并累加 366 天，平年累加 365 天",
        }
        updated_reply, fixed = review_integer_cases(reply, PythonTest(cases=cases), anchor)
        self.assertEqual(fixed.cases[0].expected, "请输入起止年份： 闰年个数：0\n总天数：1095\n")
        self.assertEqual(fixed.cases[0].raw_expected, "请输入起止年份： 闰年个数：1\n总天数：1096\n")
        self.assertEqual(fixed.cases[0].expected_source, "local_verified")
        self.assertEqual(fixed.cases[0].conflict_status, "corrected")
        self.assertEqual(fixed.cases[1].expected, "请输入起止年份： 闰年个数：1\n总天数：731\n")
        self.assertEqual(fixed.cases[1].conflict_status, "aligned")
        self.assertIn("总天数：1095", updated_reply)

    def test_score_stats_msg178_and_non_integer_mean_enrichment(self):
        cases = [
            CaseSpec(
                name="含重复最高分",
                stdin="5\n80\n90\n90\n60\n70\n",
                expected="请输入学生人数n：平均分：78.00\n高于平均分人数：2\n最高分下标：1\n",
            ),
            CaseSpec(
                name="整数平均分",
                stdin="4\n10\n20\n30\n40\n",
                expected="请输入学生人数n：平均分：25.00\n高于平均分人数：2\n最高分下标：3\n",
            ),
        ]
        reply = "```visionsoul-cases\n" + json.dumps([c.model_dump(exclude_none=True) for c in cases], ensure_ascii=False) + "\n```"
        anchor = {
            "输入来源与字段": "标准输入，学生人数n，随后n个整数成绩",
            "计算与统计口径": "平均分=总分/n，保留两位小数；统计严格大于平均分的成绩个数；取最大成绩下标",
            "输出格式要求": "控制台输出中文提示和结果，平均分两位小数，整数不带小数",
        }
        _, fixed = review_integer_cases(reply, PythonTest(cases=cases), anchor)
        self.assertIn("高于平均分人数：3", fixed.cases[0].expected)
        self.assertEqual(fixed.cases[0].conflict_status, "corrected")
        # 两组原用例均值都是整数，应自动补充 1 组非整数均值区分用例
        self.assertEqual(len(fixed.cases), 3)
        self.assertEqual(fixed.cases[2].name, "本机核算·非整数均值")
        self.assertIn("78.20", fixed.cases[2].expected)

    def test_matrix_row_max_sum_msg182_and_all_negative_row(self):
        cases = [
            CaseSpec(
                name="3x2首行最大末行最小",
                stdin="3 2\n9 8\n1 2\n-1 0\n",
                expected="请输入行数r和列数c： 每行最大值之和: 12\n矩阵最小值: -1\n",
            ),
            CaseSpec(
                name="全负行矩阵",
                stdin="2 2\n-5 -2\n-9 -3\n",
                expected="请输入行数r和列数c： 每行最大值之和: 0\n矩阵最小值: -9\n",
            ),
        ]
        reply = "```visionsoul-cases\n" + json.dumps([c.model_dump(exclude_none=True) for c in cases], ensure_ascii=False) + "\n```"
        anchor = {
            "输入来源与字段": "标准输入，行数r、列数c，随后r行c列整数",
            "计算与统计口径": "各行最大值累加得row_sum，全局最小值赋给minv",
        }
        _, fixed = review_integer_cases(reply, PythonTest(cases=cases), anchor)
        self.assertIn("每行最大值之和: 11", fixed.cases[0].expected)
        self.assertIn("矩阵最小值: -1", fixed.cases[0].expected)
        self.assertIn("每行最大值之和: -5", fixed.cases[1].expected)
        self.assertIn("矩阵最小值: -9", fixed.cases[1].expected)

    def test_even_idx_original_vs_sorted_vs_ambiguous_vs_trusted_sample(self):
        base_case = CaseSpec(
            name="c1",
            stdin="4\n4 1 3 2\n",
            expected="最小值: 1\n最大值: 4\n偶数下标之和: 99\n",
        )
        reply = "```visionsoul-cases\n" + json.dumps([base_case.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"

        # 1. 明确原数组偶数下标之和 -> 4 + 3 = 7
        _, orig_fixed = review_integer_cases(
            reply, PythonTest(cases=[base_case]),
            {"计算与统计口径": "升序排序后输出最值，并求原数组偶数下标之和"},
        )
        self.assertIn("偶数下标之和: 7", orig_fixed.cases[0].expected)
        self.assertEqual(orig_fixed.cases[0].conflict_status, "corrected")

        # 2. 明确升序排序后偶数下标之和 -> 1 + 3 = 4
        _, sorted_fixed = review_integer_cases(
            reply, PythonTest(cases=[base_case]),
            {"计算与统计口径": "先升序排序，再求排序后偶数下标之和"},
        )
        self.assertIn("偶数下标之和: 4", sorted_fixed.cases[0].expected)
        self.assertEqual(sorted_fixed.cases[0].conflict_status, "corrected")

        # 3. 顺序未指定 -> 不得擅自排序覆盖，保留原值 99
        _, ambig = review_integer_cases(
            reply, PythonTest(cases=[base_case]),
            {"计算与统计口径": "升序排序，统计偶数下标之和"},
        )
        self.assertIn("偶数下标之和: 99", ambig.cases[0].expected)
        self.assertIsNone(ambig.cases[0].conflict_status)

        # 4. 题面标准样例与本地核算冲突 -> 严格保留原值，仅标 sample_conflict
        sample_case = CaseSpec(
            name="原题样例1",
            stdin="4\n4 1 3 2\n",
            expected="最小值: 1\n最大值: 4\n偶数下标之和: 99\n",
        )
        reply_sample = "```visionsoul-cases\n" + json.dumps([sample_case.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"
        _, protected = review_integer_cases(
            reply_sample, PythonTest(cases=[sample_case]),
            {"计算与统计口径": "先升序排序，再求排序后偶数下标之和"},
        )
        self.assertIn("偶数下标之和: 99", protected.cases[0].expected)
        self.assertEqual(protected.cases[0].expected_source, "problem_sample")
        self.assertEqual(protected.cases[0].conflict_status, "sample_conflict")
        self.assertIn("偶数下标之和: 4", protected.cases[0].verified_expected)

    def test_wrong_corrected_with_trusted_expected_stays_failed_and_not_collected(self):
        settings = Settings()
        template = (
            "#include <stdio.h>\n"
            "int main(){\n"
            "    int a, b; scanf(\"%d %d\", &a, &b);\n"
            "    int ans = /*[1]*/;\n"
            "    printf(\"%d\\n\", ans);\n"
            "    return 0;\n"
            "}\n"
        )
        fill = PhotoFill(
            language="c",
            template=template,
            answers={1: "a - b"},
            uncertain=frozenset(),
            references={1: "a + b"},
            numbers=frozenset({1}),
        )
        trusted_test = tag_case_sources(
            PythonTest(cases=[CaseSpec(name="标准样例", stdin="3 5\n", expected="8\n", expected_source="local_verified")]),
        )
        # 故意给一份写错的修正版（返回 a * b = 15，与可信预期 8 冲突）
        def broken_corrected(_test):
            return PythonCheck(
                status="mismatch",
                detail="1/1 组输出与预期不一致。",
                case_results=[CaseResult(
                    name="标准样例", status="mismatch", stdin="3 5\n", expected="8\n", stdout="15\n",
                    exit_code=0, phase="run", expected_source="local_verified",
                )],
            )

        check, review = verify_photo_fill(settings, fill, trusted_test, broken_corrected, "求两数之和")
        self.assertEqual(check.status, "mismatch")
        self.assertEqual(check.case_results[0].expected, "8\n")
        self.assertNotIn("expectation_conflicts", review.view["evidence"])
        self.assertIn("修正版尚未通过全部对照", review.view["summary"])
        self.assertNotIn("自测预期待核对", review.view["summary"])

    def test_model_conflict_keeps_independent_recovery_and_honest_summary(self):
        settings = Settings()
        template = (
            "#include <stdio.h>\n"
            "int main(){\n"
            "    int x; scanf(\"%d\", &x);\n"
            "    int y = /*[1]*/;\n"
            "    printf(\"%d\\n\", y);\n"
            "    return 0;\n"
            "}\n"
        )
        fill = PhotoFill(
            language="c",
            template=template,
            answers={1: "x * 3"},
            uncertain=frozenset(),
            references={1: "x * 2"},
            numbers=frozenset({1}),
        )
        mixed_test = PythonTest(cases=[
            CaseSpec(name="可信用例", stdin="2\n", expected="4\n", expected_source="local_verified"),
            CaseSpec(name="存疑模型用例", stdin="3\n", expected="99\n", expected_source="model"),
        ])

        def corrected_with_model_conflict(_test):
            return PythonCheck(
                status="mismatch",
                detail="1/2 组输出与预期不一致。",
                case_results=[
                    CaseResult(name="可信用例", status="passed", stdin="2\n", expected="4\n", stdout="4\n",
                               exit_code=0, phase="run", expected_source="local_verified"),
                    CaseResult(name="存疑模型用例", status="mismatch", stdin="3\n", expected="99\n", stdout="6\n",
                               exit_code=0, phase="run", expected_source="model"),
                ],
            )

        check, review = verify_photo_fill(settings, fill, mixed_test, corrected_with_model_conflict, "求 2*x")
        self.assertEqual(check.status, "mismatch")
        self.assertEqual(len(review.view["evidence"]["expectation_conflicts"]), 1)
        self.assertIn("自测预期待核对", review.view["summary"])
        # 可信用例仍然独立保留，空位 [1] 在可信用例上已独立恢复，不应丢失独立证据
        card1 = next(c for c in review.view["cards"] if c["id"] == 1)
        self.assertEqual(card1["classification"], "located")
        # Keep only independently confirmed slots, without changing the failed overall verdict.
        with TemporaryDirectory(dir=ROOT) as tmp:
            import sqlite3
            db_settings = Settings(_env_file=None, mistake_profile="test", chat_database_path=Path(tmp) / "chat.sqlite3")
            reply = "```c\n" + template.replace("/*[1]*/", "x * 2") + "\n```"
            collect_mistakes(db_settings, review.view, template, request_id="req-conflict", reply=reply)
            with closing(sqlite3.connect(db_settings.mistake_database_path)) as db:
                self.assertEqual(db.execute("SELECT slot FROM mistakes").fetchall(), [(1,)])

    def test_wasi_verifier_runs_on_new_grid_paths_problem_and_respects_budget_and_safety(self):
        settings = Settings()
        # 一道本地基础核算未覆盖的新题：带障碍不规则网格从左上到右下的路径总数
        # 2x3 网格：
        # 0 0 0
        # 0 1 0  -> 只有 1 条路径 (右->右->下)
        # 3x3 网格全 0 -> C(4,2) = 6 条路径（故意把模型预期写错成 5）
        reply = (
            "[题意核对]{\"输入来源与字段\":\"标准输入，r c 及 r 行 c 列 0/1 网格\",\"字段分隔符\":\"空白\","
            "\"输入样例结构\":\"题干：首行 r c，随后 0/1 矩阵\",\"异常与边界规则\":\"1 表示障碍不可通行\","
            "\"计算与统计口径\":\"求从 (0,0) 到 (r-1,c-1) 仅向右或向下的路径数\",\"输出格式要求\":\"输出路径总数\"}\n"
            "[文件名: main.c]\n"
            "```c\n"
            "#include <stdio.h>\nint main(){return 0;}\n"
            "```\n"
            "```visionsoul-cases\n"
            "[{\"name\":\"含障碍\",\"stdin\":\"2 3\\n0 0 0\\n0 1 0\\n\",\"expected\":\"路径数: 1\\n\"},"
            "{\"name\":\"3x3无障碍\",\"stdin\":\"3 3\\n0 0 0\\n0 0 0\\n0 0 0\\n\",\"expected\":\"路径数: 5\\n\"}]\n"
            "```\n"
            "```visionsoul-verifier\n"
            "import sys\n"
            "data = list(map(int, sys.stdin.read().split()))\n"
            "r, c = data[0], data[1]\n"
            "g = [data[2 + i*c : 2 + (i+1)*c] for i in range(r)]\n"
            "def dfs(x, y):\n"
            "    if x >= r or y >= c or g[x][y] == 1:\n"
            "        return 0\n"
            "    if x == r - 1 and y == c - 1:\n"
            "        return 1\n"
            "    return dfs(x + 1, y) + dfs(x, y + 1)\n"
            "print(dfs(0, 0))\n"
            "```\n"
        )
        # 1. 解析分离：verifier 不被当成 Python 主源码，也不破坏 visionsoul-cases 提取
        clean_reply, verifier_code, skip = split_verifier_block(reply)
        self.assertIsNone(skip)
        self.assertIsNotNone(verifier_code)
        self.assertNotIn("visionsoul-verifier", clean_reply)
        source_reply, model_test = split_model_cases(reply)
        filename, _ = parse_generated_code_or_infer(source_reply)
        self.assertEqual(filename, "main.c")
        self.assertEqual(len(model_test.cases), 2)
        rendered = grounded_photo_reply(reply, [], None)
        self.assertNotIn("visionsoul-verifier", rendered)

        # 2. 真实进入 WASI 沙箱批处理：把 5 纠正为 6，保留标签与辅助证据标记
        fill_2diff = PhotoFill(
            language="c", template="/*[1]*//*[2]*/",
            answers={1: "a", 2: "b"}, uncertain=frozenset(),
            references={1: "x", 2: "y"}, numbers=frozenset({1, 2}),
        )
        tagged = tag_case_sources(model_test)
        verified_test, budget_used, meta = run_verifier_for_cases(settings, verifier_code, tagged, fill_2diff)
        self.assertTrue(meta["triggered"])
        self.assertEqual(budget_used, 1)
        self.assertEqual(meta["corrected_cases"], 1)
        self.assertEqual(meta["aligned_cases"], 1)
        self.assertEqual(verified_test.cases[0].expected, "路径数: 1\n")
        self.assertEqual(verified_test.cases[0].expected_source, "verifier_assisted")
        self.assertEqual(verified_test.cases[1].expected, "路径数: 6\n")
        self.assertEqual(verified_test.cases[1].raw_expected, "路径数: 5\n")
        self.assertEqual(verified_test.cases[1].conflict_status, "corrected")

        # 3. 预算不足（3 个差异空位，MAX_RUNS=5 无余量）-> 跳过 verifier，预算消耗 0
        fill_3diff = PhotoFill(
            language="c", template="/*[1]*//*[2]*//*[3]*/",
            answers={1: "a", 2: "b", 3: "c"}, uncertain=frozenset(),
            references={1: "x", 2: "y", 3: "z"}, numbers=frozenset({1, 2, 3}),
        )
        skipped_test, skipped_budget, skipped_meta = run_verifier_for_cases(settings, verifier_code, tagged, fill_3diff)
        self.assertFalse(skipped_meta["triggered"])
        self.assertEqual(skipped_budget, 0)
        self.assertEqual(skipped_meta["skipped_reason"], "budget")
        self.assertEqual(skipped_test.cases[1].expected, "路径数: 5\n")

        # 4. 安全与异常降级：禁用导入、脚本除零异常、重复块均不影响主解
        bad_import_reply = "```visionsoul-verifier\nimport os\nprint(1)\n```"
        _, code_bad, reason_bad = split_verifier_block(bad_import_reply)
        self.assertIsNone(code_bad)
        self.assertIn("forbidden_import", reason_bad)

        dup_reply = "```visionsoul-verifier\nprint(1)\n```\n```visionsoul-verifier\nprint(2)\n```"
        _, code_dup, reason_dup = split_verifier_block(dup_reply)
        self.assertIsNone(code_dup)
        self.assertEqual(reason_dup, "duplicate_blocks")

        crash_test, crash_budget, crash_meta = run_verifier_for_cases(settings, "print(1 // 0)", tagged, fill_2diff)
        self.assertEqual(crash_budget, 1)
        self.assertEqual(crash_meta["corrected_cases"], 0)
        self.assertEqual(crash_test.cases[1].expected, "路径数: 5\n")

    def test_score_and_matrix_synonym_wording_from_manual_round(self):
        # 复现测试库 MSG 188（测试20）真实措辞：“above统计高于均值人数”
        case_188 = CaseSpec(
            name="3人60/70/90",
            stdin="3\n60 70 90\n",
            expected="请输入学生人数n：平均分：73.33\n高于平均分人数：2\n最高分下标：2\n",
        )
        reply_188 = "```visionsoul-cases\n" + json.dumps([case_188.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"
        anchor_188 = {
            "输入来源与字段": "标准输入，学生人数n(整数)，各学生分数(整数)",
            "计算与统计口径": "sum累计总分，avg为总分/人数（浮点），above统计高于均值人数，max_i为最高分下标",
            "输出格式要求": "屏幕先输出提示语，随后输出平均分(%.2f)、高于平均分人数、最高分下标的标签行",
        }
        _, fixed_188 = review_integer_cases(reply_188, PythonTest(cases=[case_188]), anchor_188)
        self.assertIn("高于平均分人数：1", fixed_188.cases[0].expected)
        self.assertEqual(fixed_188.cases[0].expected_source, "local_verified")
        self.assertEqual(fixed_188.cases[0].conflict_status, "corrected")

        # 复现测试库 MSG 190（测试21）真实措辞：“每行求最大值后求和，另求整个矩阵最小值”
        case_190 = CaseSpec(
            name="3x2矩阵",
            stdin="3 2\n9 8\n1 2\n-1 0\n",
            expected="请输入行数r和列数c： 每行最大值之和: 12\n矩阵最小值: -1\n",
        )
        reply_190 = "```visionsoul-cases\n" + json.dumps([case_190.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"
        anchor_190 = {
            "输入来源与字段": "标准输入，行列数 r c（整数）、矩阵元素（整数）",
            "计算与统计口径": "每行求最大值后求和，另求整个矩阵最小值",
        }
        _, fixed_190 = review_integer_cases(reply_190, PythonTest(cases=[case_190]), anchor_190)
        self.assertIn("每行最大值之和: 11", fixed_190.cases[0].expected)
        self.assertEqual(fixed_190.cases[0].expected_source, "local_verified")

    def test_raw_c_slots_recovers_missing_end_label_via_unique_anchor(self):
        from app.services.photo_fill import parse_photo_fill

        # 复现测试23（MSG 192）：raw_source 漏抄了第 3 行的 // 填空题③，但 anchors["3"] 与原行唯一匹配
        payload = json.dumps({
            "version": 2,
            "language": "c",
            "raw_source": (
                "#include <stdio.h>\nint main(){\n"
                "    if(g[0][0] == 0) dp[0][0] = 1; // 填空题①\n"
                "    if(g[0][j] == 0) dp[0][j] = dp[0][j - 1]; // 填空题②\n"
                "    if(g[i][0] == 0) dp[i][0] = 1;\n"
                "    dp[i][j] = dp[i - 1][j] + dp[i][j - 1]; // 填空题④\n"
                "    dp[i][j] = 1; // 填空题⑤\n"
                "    return 0;\n}\n"
            ),
            "visible_ids": [1, 2, 3, 4, 5],
            "anchors": {
                "1": {"text": "if(g[0][0] == 0) dp[0][0] = 1; // 填空题①"},
                "2": {"text": "if(g[0][j] == 0) dp[0][j] = dp[0][j - 1]; // 填空题②"},
                "3": {"text": "if(g[i][0] == 0) dp[i][0] = 1; // 填空题③"},
                "4": {"text": "dp[i][j] = dp[i - 1][j] + dp[i][j - 1]; // 填空题④"},
                "5": {"text": "dp[i][j] = 1; // 填空题⑤"},
            },
            "references": {
                "1": "if(g[0][0] == 0) dp[0][0] = 1;",
                "2": "if(g[0][j] == 0) dp[0][j] = dp[0][j - 1];",
                "3": "if(g[i][0] == 0) dp[i][0] = dp[i - 1][0];",
                "4": "dp[i][j] = dp[i - 1][j] + dp[i][j - 1];",
                "5": "dp[i][j] = 0;",
            },
            "uncertain": [],
        }, ensure_ascii=False)
        fill = parse_photo_fill(payload)
        self.assertFalse(fill.blocked)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.numbers, frozenset({1, 2, 3, 4, 5}))
        self.assertEqual(fill.answers[3], "if(g[i][0] == 0) dp[i][0] = 1;")
        self.assertEqual(fill.references[3], "if(g[i][0] == 0) dp[i][0] = dp[i - 1][0];")

        # 反例：raw_source 有两行完全相同的候选行时，拒绝猜测乱绑
        ambig_payload = json.dumps({
            "version": 2,
            "language": "c",
            "raw_source": (
                "#include <stdio.h>\nint main(){\n"
                "    x = 1; // 填空题①\n"
                "    y = 2;\n"
                "    y = 2;\n"
                "    return 0;\n}\n"
            ),
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"text": "x = 1; // 填空题①"},
                "2": {"text": "y = 2; // 填空题②"},
            },
            "references": {"1": "x = 1;", "2": "y = 3;"},
            "uncertain": [],
        }, ensure_ascii=False)
        ambig_fill = parse_photo_fill(ambig_payload)
        self.assertIsNotNone(ambig_fill.problem)
        self.assertIn("[2]", ambig_fill.problem)

    def test_same_solution_allows_nonsemantic_style_and_rejects_semantic_changes(self):
        from app.services.photo_fill import _same_solution

        ref = "#include <stdio.h>\nint main(){\nint a=1;\nif(a>0) printf(\"%d\\n\", a);\nreturn 0;\n}"
        # 允许：int main(void) 与单条简单语句外层冗余花括号、注释差异
        style_ok = "#include <stdio.h>\nint main(void){\nint a=1;\n// 注释\nif(a>0) { printf(\"%d\\n\", a); }\nreturn 0;\n}"
        self.assertTrue(_same_solution(ref, style_ok, "c"))

        # 严格拒绝：比较符、格式符、循环/控制流、运算符实质改变
        bad_cmp = ref.replace("a>0", "a>=0")
        bad_fmt = ref.replace("%d", "%.2f")
        bad_val = ref.replace("a=1", "a=2")
        self.assertFalse(_same_solution(ref, bad_cmp, "c"))
        self.assertFalse(_same_solution(ref, bad_fmt, "c"))
        self.assertFalse(_same_solution(ref, bad_val, "c"))

    def test_explain_high_first_read_applies_only_to_1_or_2_images_and_skips_nonblocking_retry(self):
        from io import BytesIO
        from PIL import Image
        from app.services.chat import ChatService
        from app.services.deepseek import ModelReply
        from app.services.images import save_image

        buf = BytesIO()
        Image.new("RGB", (320, 180), "white").save(buf, format="PNG")
        png = buf.getvalue()

        with TemporaryDirectory(dir=ROOT) as tmp:
            tmp_path = Path(tmp)
            settings = Settings(
                deepseek_image_detail="low",
                mistake_profile="test",
                chat_database_path=tmp_path / "chat.sqlite3",
                image_storage_dir=tmp_path / "images",
                local_source_workspace=tmp_path / "ws",
            )
            (tmp_path / "images").mkdir(parents=True, exist_ok=True)
            img1 = save_image(png, settings).image_id
            img2 = save_image(png, settings).image_id
            img3 = save_image(png, settings).image_id

            recorded_details: list[list[str]] = []

            class FakeClient:
                def complete(self, messages, **_kw):
                    details = []
                    for m in messages:
                        c = m.get("content")
                        if isinstance(c, list):
                            for p in c:
                                if p.get("type") == "image_url":
                                    details.append(p["image_url"]["detail"])
                    recorded_details.append(details)
                    # 返回完整 1 空 C 讲解，但在修正版中故意加一行空外辅助变量（触发非阻塞“骨架语句不一致”）
                    reply = (
                        '[题意核对]{"输入来源与字段":"标准输入，整数x","字段分隔符":"空白",'
                        '"输入样例结构":"题干：一行一个整数","异常与边界规则":"无",'
                        '"计算与统计口径":"输出x+1","输出格式要求":"输出整数并换行"}\n'
                        '[图片填空]{"version":2,"language":"c","raw_source":"#include <stdio.h>\\nint main(){\\nint x; scanf(\\"%d\\", &x);\\nint y = x; // 填空题①\\nprintf(\\"%d\\\\n\\", y);\\nreturn 0;\\n}\\n",'
                        '"visible_ids":[1],"anchors":{"1":{"text":"int y = x; // 填空题①"}},"uncertain":[],'
                        '"references":{"1":"int y = x + 1;"}}\n'
                        '[文件名: main.c]\n```c\n#include <stdio.h>\n// 读入整数并输出加1结果\nint main(){\nint x; int extra = 0; scanf("%d", &x);\nint y = x + 1;\nprintf("%d\\n", y);\nreturn 0;\n}\n```\n'
                        '```visionsoul-cases\n[{"name":"c1","stdin":"3\\n","expected":"4\\n"}]\n```\n'
                        '一、题意与整体思路\n读入x并输出x+1。\n二、分代码块逐段精讲\n读入与计算。\n三、样例执行过程推演\n输入3输出4。\n四、初学者易错点拆解\n注意加1。'
                    )
                    return ModelReply(answer=reply, model="fake", usage=None, truncated=False)

            svc = ChatService(settings, FakeClient())
            # 1. explain + 1 图 -> 默认 high，且非阻塞骨架差异不浪费第 2 次调用
            recorded_details.clear()
            svc.send(request_id="r1", conversation_id=None, image_id=None, message="", space="explain", image_ids=[img1])
            self.assertEqual(recorded_details, [["high"]])

            # 2. explain + 2 图 -> 两张均默认 high，仅 1 次调用
            recorded_details.clear()
            svc.send(request_id="r2", conversation_id=None, image_id=None, message="", space="explain", image_ids=[img1, img2])
            self.assertEqual(recorded_details, [["high", "high"]])

            # 3. explain + 3 图 -> 保持默认 low（首轮 3 张均为 low）
            recorded_details.clear()
            svc.send(request_id="r3", conversation_id=None, image_id=None, message="", space="explain", image_ids=[img1, img2, img3])
            self.assertEqual(recorded_details[0], ["low", "low", "low"])

            # 4. work 空间（普通做题）+ 1 图 -> 保持默认 low
            recorded_details.clear()
            svc.send(request_id="r4", conversation_id=None, image_id=None, message="写出C程序", space="work", image_ids=[img1])
            self.assertEqual(recorded_details[0], ["low"])

    def test_recover_answers_from_labeled_anchors_without_affecting_true_blank_problem(self):
        from app.services.photo_fill import parse_photo_fill

        # 正例（复现测试24 MSG 198）：模板写了整行 /*[n]*/、answers={}，但 anchors 明确抄录了带 // 填空题① 的学生原答
        payload = json.dumps({
            "version": 2,
            "language": "c",
            "template": (
                "#include <stdio.h>\nint main(){\n"
                "    /*[1]*/\n"
                "    /*[2]*/\n"
                "    {\n"
                "        mid = (left + right) / 2;\n"
                "    }\n"
                "    return 0;\n}\n"
            ),
            "visible_ids": [1, 2],
            "answers": {},
            "anchors": {
                "1": {"text": "int left = 0, right = n - 1, pos = -1; // 填空题①"},
                "2": {"text": "while(left < right) // 填空题②"},
            },
            "references": {
                "1": "int left = 0, right = n - 1, pos = -1;",
                "2": "while(left <= right)",
            },
            "uncertain": [],
        }, ensure_ascii=False)
        fill = parse_photo_fill(payload)
        self.assertFalse(fill.blocked)
        self.assertEqual(fill.answers[1], "int left = 0, right = n - 1, pos = -1;")
        self.assertEqual(fill.answers[2], "while(left < right)")
        self.assertEqual(fill.references[2], "while(left <= right)")

        # 反例（真正空白题）：anchors 里是占位符 /*[1]*/ 或 ____，绝不能误恢复成作答
        blank_payload = json.dumps({
            "version": 2,
            "language": "c",
            "template": "#include <stdio.h>\nint main(){\n    /*[1]*/\n    return 0;\n}\n",
            "visible_ids": [1],
            "answers": {},
            "anchors": {"1": {"text": "while(____) // 填空题①"}},
            "references": {"1": "while(left <= right)"},
            "uncertain": [],
        }, ensure_ascii=False)
        blank_fill = parse_photo_fill(blank_payload)
        self.assertEqual(blank_fill.answers, {})

    def test_raw_c_slots_never_wraps_multiline_or_if_ref_with_return(self):
        from app.services.photo_fill import parse_photo_fill

        payload = json.dumps({
            "version": 2,
            "language": "c",
            "raw_source": (
                "#include <stdio.h>\nint fib(int n){\n"
                "    if(n == 1) return 1; // 填空题①\n"
                "    return fib(n - 1) + fib(n - 2); // 填空题②\n"
                "}\n"
            ),
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"text": "if(n == 1) return 1; // 填空题①"},
                "2": {"text": "return fib(n - 1) + fib(n - 2); // 填空题②"},
            },
            "references": {
                "1": "if(n <= 2) return 1;",
                "2": "if(n == 2) return 1;\n    return fib(n - 1) + fib(n - 2);",
            },
            "uncertain": [],
        }, ensure_ascii=False)
        fill = parse_photo_fill(payload)
        self.assertFalse(fill.references[2].startswith("return if"))
        self.assertTrue(fill.references[2].startswith("if(n == 2)"))

    def test_matrix_diag_and_array_search_local_verifiers(self):
        # 复现测试26（MSG 208）：2x2 方阵 1 2 / 3 4，模型把副对角线 2+3 算成 4
        diag_case = CaseSpec(
            name="偶数阶2",
            stdin="2\n1 2\n3 4\n",
            expected="请输入方阵阶数n：主对角线之和：5\n副对角线之和：4\n去重总和：9\n",
        )
        r_diag = "```visionsoul-cases\n" + json.dumps([diag_case.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"
        _, fixed_diag = review_integer_cases(
            r_diag, PythonTest(cases=[diag_case]),
            {"计算与统计口径": "求方阵主对角线之和、副对角线之和及去重总和"},
        )
        self.assertIn("副对角线之和：5", fixed_diag.cases[0].expected)
        self.assertIn("去重总和：10", fixed_diag.cases[0].expected)
        self.assertEqual(fixed_diag.cases[0].expected_source, "local_verified")

        # 复现测试24（MSG 206）：有序数组查找目标下标 -> 标为 local_verified，防止错修正版被误报为预期待核对
        search_case = CaseSpec(
            name="末位命中",
            stdin="5\n1 3 5 7 9\n9\n",
            expected="请输入升序数组长度n: 请输入查找目标key: 目标下标: 4\n",
        )
        r_search = "```visionsoul-cases\n" + json.dumps([search_case.model_dump(exclude_none=True)], ensure_ascii=False) + "\n```"
        _, fixed_search = review_integer_cases(
            r_search, PythonTest(cases=[search_case]),
            {"输入来源与字段": "数组长度n、升序数组、目标key", "计算与统计口径": "二分查找目标下标，未找到输出-1"},
        )
        self.assertEqual(fixed_search.cases[0].expected_source, "local_verified")
        self.assertEqual(fixed_search.cases[0].conflict_status, "aligned")

    def test_align_statements_syncs_forgotten_ref_from_corrected_code_msg212(self):
        from app.services.c_sandbox import run_c_sandbox
        from app.services.photo_fill import extract_photo_fill

        # 复现测试24（MSG 212）：修正版源码里空位⑤已正确改为 else if(a[mid] < key)，
        # 但 [图片填空] JSON 的 references["5"] 手滑照抄了原答 else if(a[mid] > key)。
        reply = (
            '[图片填空]{"version":2,"language":"c","raw_source":'
            '"#include <stdio.h>\\nint main(){\\nint n, i, key, mid, a[50];\\n'
            'scanf(\\"%d\\", &n);\\nfor(i = 0; i < n; i++) scanf(\\"%d\\", &a[i]);\\nscanf(\\"%d\\", &key);\\n'
            'int left = 0, right = n - 1, pos = -1; // 填空题①\\n'
            'while(left < right) // 填空题②\\n{\\n'
            'mid = (left + right) / 2; // 填空题③\\n'
            'if(a[mid] == key) // 填空题④\\n{ pos = mid; break; }\\n'
            'else if(a[mid] > key) // 填空题⑤\\nleft = mid + 1;\\nelse\\nright = mid - 1;\\n}\\n'
            'printf(\\"%d\\\\n\\", pos);\\nreturn 0;\\n}\\n",'
            '"visible_ids":[1,2,3,4,5],"anchors":{'
            '"1":{"text":"int left = 0, right = n - 1, pos = -1; // 填空题①"},'
            '"2":{"text":"while(left < right) // 填空题②"},'
            '"3":{"text":"mid = (left + right) / 2; // 填空题③"},'
            '"4":{"text":"if(a[mid] == key) // 填空题④"},'
            '"5":{"text":"else if(a[mid] > key) // 填空题⑤"}},'
            '"references":{"1":"int left = 0, right = n - 1, pos = -1;","2":"while(left <= right)",'
            '"3":"mid = (left + right) / 2;","4":"if(a[mid] == key)","5":"else if(a[mid] > key)"},"uncertain":[]}\n'
            '[文件名: main.c]\n```c\n#include <stdio.h>\nint main(){\nint n, i, key, mid, a[50];\n'
            'scanf("%d", &n);\nfor(i = 0; i < n; i++) scanf("%d", &a[i]);\nscanf("%d", &key);\n'
            'int left = 0, right = n - 1, pos = -1; // 填空①\n'
            'while(left <= right) // 填空②\n{\n'
            'mid = (left + right) / 2; // 填空③\n'
            'if(a[mid] == key) // 填空④\n{ pos = mid; break; }\n'
            'else if(a[mid] < key) // 填空⑤：目标在右半区\nleft = mid + 1;\nelse\nright = mid - 1;\n}\n'
            'printf("%d\\n", pos);\nreturn 0;\n}\n```\n'
        )
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertEqual(fill.answers[5], "else if(a[mid] > key)")
        self.assertEqual(fill.references[5], "else if(a[mid] < key)")

        # 真实跑 WASI 沙箱验证 [2] 和 [5] 双双精准 located！
        settings = Settings()
        test = PythonTest(cases=[
            CaseSpec(name="命中末尾", stdin="4\n2 4 6 8\n8\n", expected="3\n", expected_source="local_verified"),
            CaseSpec(name="命中左半", stdin="5\n1 3 5 7 9\n1\n", expected="0\n", expected_source="local_verified"),
        ])
        _, code = parse_generated_code_or_infer(reply)
        check, review = verify_photo_fill(settings, fill, test, lambda t: run_c_sandbox(settings, code, "c", t), "二分查找")
        self.assertEqual(check.status, "passed")
        located = sorted(c["id"] for c in review.view["cards"] if c["classification"] == "located")
        self.assertEqual(located, [2, 5])

    def test_high_first_read_still_retries_when_multiple_slots_degrade_to_isolated_digits(self):
        from io import BytesIO
        from PIL import Image
        from app.services.chat import ChatService
        from app.services.deepseek import ModelReply
        from app.services.images import save_image

        buf = BytesIO()
        Image.new("RGB", (320, 180), "white").save(buf, format="PNG")
        png = buf.getvalue()

        with TemporaryDirectory(dir=ROOT) as tmp:
            tmp_path = Path(tmp)
            settings = Settings(
                deepseek_image_detail="low",
                mistake_profile="test",
                chat_database_path=tmp_path / "chat.sqlite3",
                image_storage_dir=tmp_path / "images",
                local_source_workspace=tmp_path / "ws",
            )
            (tmp_path / "images").mkdir(parents=True, exist_ok=True)
            img1 = save_image(png, settings).image_id

            calls = []

            class FakeClient:
                def complete(self, messages, **_kw):
                    calls.append(messages)
                    if len(calls) == 1:
                        # 复现测试29（MSG 216）：高清首读下把 2 个空位抠成了孤立数字 "0"
                        reply = (
                            '[题意核对]{"输入来源与字段":"标准输入，n和数组","字段分隔符":"空白",'
                            '"输入样例结构":"题干：首行n，后n个数","异常与边界规则":"无",'
                            '"计算与统计口径":"求和","输出格式要求":"输出整数"}\n'
                            '[图片填空]{"version":2,"language":"c","template":"#include <stdio.h>\\nint main(){\\nint n,i,s=0; scanf(\\"%d\\",&n);\\nfor(i=/*[1]*/;i<n;i++) s+=i;\\nfor(i=/*[2]*/;i<n;i++) s+=i;\\nprintf(\\"%d\\\\n\\",s); return 0;}\\n",'
                            '"visible_ids":[1,2],"answers":{"1":"0","2":"0"},"uncertain":[],"references":{"1":"0","2":"0"}}\n'
                            '[文件名: main.c]\n```c\n#include <stdio.h>\n// 求和\nint main(){\nint n,i,s=0; scanf("%d",&n);\nfor(i=0;i<n;i++) s+=i;\nfor(i=0;i<n;i++) s+=i;\nprintf("%d\\n",s); return 0;}\n```\n'
                            '```visionsoul-cases\n[{"name":"c1","stdin":"3\\n","expected":"6\\n"}]\n```\n'
                            '一、题意与整体思路\n求和。\n二、分代码块逐段精讲\n循环。\n三、样例执行过程推演\n输入3输出6。\n四、初学者易错点拆解\n注意边界。'
                        )
                    else:
                        reply = (
                            '[题意核对]{"输入来源与字段":"标准输入，n和数组","字段分隔符":"空白",'
                            '"输入样例结构":"题干：首行n，后n个数","异常与边界规则":"无",'
                            '"计算与统计口径":"求和","输出格式要求":"输出整数"}\n'
                            '[图片填空]{"version":2,"language":"c","raw_source":"#include <stdio.h>\\nint main(){\\nint n,i,s=0; scanf(\\"%d\\",&n);\\nfor(i=0;i<n;i++) // 填空题①\\ns+=i;\\nfor(i=0;i<=n;i++) // 填空题②\\ns+=i;\\nprintf(\\"%d\\\\n\\",s); return 0;}\\n",'
                            '"visible_ids":[1,2],"anchors":{"1":{"text":"for(i=0;i<n;i++) // 填空题①"},"2":{"text":"for(i=0;i<=n;i++) // 填空题②"}},"uncertain":[],"references":{"1":"for(i=0;i<n;i++)","2":"for(i=0;i<n;i++)"}}\n'
                            '[文件名: main.c]\n```c\n#include <stdio.h>\n// 求和\nint main(){\nint n,i,s=0; scanf("%d",&n);\nfor(i=0;i<n;i++)\ns+=i;\nfor(i=0;i<n;i++)\ns+=i;\nprintf("%d\\n",s); return 0;}\n```\n'
                            '```visionsoul-cases\n[{"name":"c1","stdin":"3\\n","expected":"6\\n"}]\n```\n'
                            '一、题意与整体思路\n求和。\n二、分代码块逐段精讲\n循环。\n三、样例执行过程推演\n输入3输出6。\n四、初学者易错点拆解\n注意边界。'
                        )
                    return ModelReply(answer=reply, model="fake", usage=None, truncated=False)

            svc = ChatService(settings, FakeClient())
            svc.send(request_id="r-iso-digits", conversation_id=None, image_id=None, message="", space="explain", image_ids=[img1])
            self.assertEqual(len(calls), 2)
            self.assertIn("孤立数字", calls[1][0]["content"])


if __name__ == "__main__":
    unittest.main()
