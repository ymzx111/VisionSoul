import unittest
from app.services.photo_cases import review_integer_cases
from app.services.python_sandbox import PythonTest


def review(rule, stdin, expected, *, code="", source="model", video=False):
    block = "```visionsoul-cases\n[]\n```"
    reply = f"```c\n{code}\n```\n{block}"
    test = PythonTest(cases=[dict(stdin=stdin, expected=expected, expected_source=source)])
    return review_integer_cases(reply, test, {"计算与统计口径": rule}, video=video)[1].cases


class ExpectedCases(unittest.TestCase):
    def test_negative_and_zero_endpoints(self):
        for label, rem in (("奇数", 1), ("偶数", 0)):
            for lo, hi in ((-8, -1), (-3, 3), (0, 0), (5, 12)):
                cases = review(f"统计闭区间内{label}个数", f"{lo} {hi}", "个数: 99", video=True)
                self.assertEqual(cases[0].expected, f"个数: {sum(n%2==rem for n in range(lo,hi+1))}")
                self.assertEqual(cases[0].raw_expected, "个数: 99")

    def test_no_guess_or_overwrite(self):
        rule = "统计闭区间内奇数个数"
        for src in ("user", "problem_sample"):
            case, = review(rule, "3 7", "个数: 9", source=src)
            self.assertEqual(case.expected, "个数: 9")
            self.assertEqual(case.conflict_status, "sample_conflict")
        for text, data in ((rule, "7 3"), (rule, "a b"), (rule+"且是质数", "3 7")):
            self.assertEqual(review(text, data, "个数: 9")[0].expected, "个数: 9")

    def test_endpoint_and_three_digit_restriction(self):
        rule = "统计闭区间内三位水仙花数个数"
        first, extra = review(rule, "360 410", "个数: 9")
        self.assertEqual((first.expected, extra.expected, extra.stdin.strip()), ("个数: 3", "个数: 3", "360 407"))
        self.assertEqual(review(rule, "1 999", "个数: 0")[0].expected, "个数: 4")

    def test_matrix_direction_must_agree(self):
        src = "2\n-1 -2\n-3 -9"
        rule = "主对角线和与最大行和"
        expected = "对角线: 0 最大行和: 0"
        self.assertEqual(review(rule, src, expected)[0].expected, "对角线: -10 最大行和: -3")
        case, = review(rule, src, expected, code="// 副对角线")
        self.assertEqual(case.expected, expected)
        self.assertIn("冲突", case.verify_basis)
