import unittest

from test_p225 import review


class CaseReliabilityTests(unittest.TestCase):
    def test_count_changed_letters_in_both_directions(self):
        for rule, expected in [("小写转大写，统计转换个数", "ABA3 2"),
                               ("大写转小写，统计转换个数", "aba3 1")]:
            case, = review(rule, "aBa3", expected[:-1]+"9")
            self.assertEqual(case.expected, expected)
            self.assertEqual(case.conflict_status, "corrected")

    def test_interval_order_and_constraints(self):
        rule = "先交换使 a ≤ b，然后计算闭区间[a,b]中偶数的数量"
        case, = review(rule, "6 -3", "偶数个数：0", video=True)
        self.assertEqual(case.expected, "偶数个数：5")
        case, = review(rule+"且是3的倍数", "6 -3", "偶数个数：2")
        self.assertEqual(case.expected, "偶数个数：2")

    def test_group_extrema_and_negative_amounts(self):
        data = "3\nx -10\ny -3\nx 2"
        for rule, expected in [("按类别累加金额，取总额最大类别", "y -3"),
                               ("分类求和取总金额最低", "x -8")]:
            case, = review(rule, data, "x 2")
            self.assertEqual(case.expected, expected)
            self.assertEqual(case.raw_expected, "x 2")

    def test_group_abstains_on_tie_and_malformed_record(self):
        for data in ("3\nx 4\ny 6\nx 2", "2\nx 1", "2\nx 1\ny 1.5"):
            case, = review("分组求和取总额最大值", data, "x 9")
            self.assertEqual(case.expected_source, "model")

    def test_probe_distinguishes_without_replacing_trusted_cases(self):
        rule = "统计首字母属于 a,e,i,o,u（不区分大小写）的单词个数"
        case, probe = review(rule, "boat apple", "元音开头: 2")
        self.assertEqual(case.expected, "元音开头: 1")
        self.assertIn(probe.stdin[0].lower(), "aeiou")
        self.assertNotIn(probe.stdin[-1].lower(), "aeiou")
        for source in ("user", "problem_sample"):
            case, = review(rule, "boat apple", "元音开头: 2", source=source)
            self.assertEqual(case.expected, "元音开头: 2")
            self.assertEqual(case.conflict_status, "sample_conflict")
        self.assertEqual(len(review(rule, "ant", "元音开头: 1")), 1)
