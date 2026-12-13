"""Offline regression bank. Run unittest discover -s tests -p test_fill_bank.py."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import Settings
from app.services.fill_analysis import analyze_fill
from app.services.python_sandbox import CaseSpec, PythonTest
from app.services.local_ide import split_model_cases
from app.services.photo_cases import review_integer_cases


def program(body, functions=""):
    return '#include <stdio.h>\n' + functions + '\nint main(void){\n' + body + '\nreturn 0;\n}'


# Each row carries the original answer and an independently specified expected result.
BANK = [
    ("递归阶乘", "c", program('int n; scanf("%d",&n); printf("%d",fact(n));',
        'int fact(int n){return n==0 ? 1 : n /*[1]*/ fact(n-1);}'),
     "+", "*", [("5", "120"), ("0", "1")]),
    ("字符串结束符", "c", program('char s[20]; scanf("%19s",s); int i=0;\n'
        "while(s[i] /*[1]*/ '\\0') i++;\nprintf(\"%d\",i);"),
     "==", "!=", [("Hello", "5"), ("z", "1")]),
    ("二维数组副对角线", "c", program('int a[2][2]={{1,4},{5,2}},sum=0;\n'
        'for(int i=0;i<2;i++) sum+=a[i][/*[1]*/];\nprintf("%d",sum);'),
     "i", "1-i", [("", "9")]),
    ("结构体成员", "c", program('struct Item {int price,qty;} p={7,3};\n'
        'printf("%d",p.price*p./*[1]*/);'), "price", "qty", [("", "21")]),
    ("指针偏移", "c", program('int a[]={2,7,3}; int *p=a;\nprintf("%d",*(p+/*[1]*/));'),
     "0", "1", [("", "7")]),
    ("除零", "python", "n=int(input())\nprint(12 // (___1___))\n",
     "n-1", "n", [("1", "12")]),
    ("下标越界", "python", "a=[5,7,9]\nprint(a[___1___])\n",
     "len(a)", "len(a)-1", [("", "9")]),
]


class FillBank(unittest.TestCase):
    def test_output_cap_is_not_automatically_a_loop_or_wrong_answer(self):
        settings = Settings(_env_file=None)
        if not settings.c_sandbox_compiler.is_file():
            self.skipTest("C WASI unavailable")
        source = program("for(int i=0;i</*[1]*/;i++) putchar('x');")
        result = analyze_fill(settings, "c", source, {1:"20000"}, {1:"1"},
                              PythonTest(cases=[CaseSpec(stdin="", expected="x")]))
        card = result.review.view["cards"][0]
        self.assertEqual(result.report["status"], "limit")
        self.assertEqual(card["classification"], "unverified")
        self.assertIn("输出超过", card["reason"])
        self.assertNotIn("死循环", card["reason"])

    def test_realistic_factorial_contract(self):
        anchor = {"输入来源与字段":"标准输入，整数 n（0≤n≤10）", "计算与统计口径":"用递归计算 n 的阶乘",
                  "输出格式要求":"屏幕输出唯一一行阶乘结果并换行"}
        test = PythonTest(cases=[CaseSpec(stdin="5", expected="16")])
        text = "```python\nprint(16)\n```\n```visionsoul-cases\n[]\n```\n"
        self.assertEqual(review_integer_cases(text, test, anchor)[1].cases[0].expected, "120")

    def test_wrong_model_expectations_are_recomputed_without_using_stdout(self):
        for inputs, rule, stdin, result in [
            ("非负整数 n", "递归求 n 的阶乘", "5", "120"),
            ("整数 n", "计算n阶乘", "0", "1"),
            ("两个整数", "求最大公约数", "12 18", "6"),
            ("两个整数", "输出较小值", "-2 9", "-2"),
            ("数组长度n与n个整数", "数组求和", "3 1 -3 7", "5"),
            ("n个整数", "数组最大值", "2 -10 -3", "-3"),
        ]:
            with self.subTest(rule=rule):
                anchor = {"输入来源与字段":inputs, "计算与统计口径":rule, "输出格式要求":"输出一个整数并换行"}
                test = PythonTest(cases=[CaseSpec(stdin=stdin, expected="99\n")])
                text = "```python\nprint(99)\n```\n```visionsoul-cases\n[]\n```\n"
                reply, checked = review_integer_cases(text, test, anchor)
                self.assertEqual(checked.cases[0].expected, result+"\n")
                self.assertEqual(split_model_cases(reply)[1].cases, checked.cases)
                self.assertEqual(test.cases[0].expected, "99\n")
                self.assertIn("本机核算", checked.cases[0].name)

    def test_ambiguous_contracts_retain_original_expectations(self):
        for rule, stdin, output in [
            ("数组求和", "2 5", "一个整数"), ("数组求和取模", "2 5 6", "一个整数"),
            ("数组求和", "2 5 6", "先打印提示再输出一个整数"),
            ("数组最大值减最小值", "2 5 6", "一个整数"),
        ]:
            test = PythonTest(cases=[CaseSpec(stdin=stdin, expected="99")])
            anchor = {"输入来源与字段":"数组长度n与n个整数", "计算与统计口径":rule, "输出格式要求":output}
            self.assertIs(review_integer_cases("```visionsoul-cases\n[]\n```\n", test, anchor)[1], test)

    def test_same_wrong_output_is_not_proof_that_the_expected_value_is_right(self):
        from app.services.fill_presentation import compact_review
        case = dict(status="mismatch", stdin="5", actual="120", expected="16", name="阶乘",
                    phase="run", exit_code=0, diagnostic="", difference=None)
        run = dict(number=1, label="原答", status="mismatch", changed=[], diagnostic="", cases=[case], syntax=False)
        report = {"runs":[run], "blanks":[]}
        view = compact_review(report, "", {}, corrected=dict(run, number=2, label="修正版"))
        self.assertIn("核对样例预期", view["summary"])
        self.assertEqual(view["evidence"]["runs"][1]["cases"][0]["expected"], "16")

    def test_offline_original_and_repair(self):
        settings = Settings(_env_file=None)
        for name, language, template, original, reference, pairs in BANK:
            with self.subTest(name=name), patch("app.services.deepseek.DeepSeekClient.complete",
                                                 side_effect=AssertionError("模型调用")) as model:
                runtime = (settings.c_sandbox_compiler if language == "c"
                           else settings.python_sandbox_runtime / "python.wasm")
                if not runtime.is_file():
                    self.skipTest(f"{language} WASI unavailable")
                test = PythonTest(cases=[CaseSpec(name=f"{name}{i}", stdin=s, expected=e)
                                         for i, (s, e) in enumerate(pairs)])
                analysis = analyze_fill(settings, language, template, {1:original}, {1:reference}, test, name)
                runs = analysis.report["runs"]
                self.assertEqual(runs[0]["status"], "failed" if language == "python" else "mismatch")
                self.assertEqual(runs[-1]["status"], "passed", runs[-1]["diagnostic"])
                self.assertEqual([c["actual"].strip() for c in runs[-1]["cases"]], [e for _, e in pairs])
                self.assertEqual(analysis.report["blanks"][0]["classification"], "located")
                if language == "python":
                    reason = analysis.review.view["cards"][0]["reason"]
                    self.assertIn("除数为 0" if name == "除零" else "下标越界", reason)
                    self.assertNotIn("（空）", reason)
                self.assertLessEqual(len(runs), 5)
                model.assert_not_called()
