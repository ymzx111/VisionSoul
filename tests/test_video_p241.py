import unittest
from app.services.photo_cases import _video_divisible_count
from app.services.python_sandbox import PythonTest, CaseSpec
from app.services.video_reading import visual_clarification


class VideoDeliveryRecovery(unittest.TestCase):
    def test_private_structure_is_not_a_question(self):
        text = visual_clarification('[图片填空]{"raw_source":"int main()"}\n[题意核对]{}', None)
        self.assertNotIn("raw_source", text)
        self.assertNotIn("[题意核对]", text)
        self.assertIn("请在聊天框", text)

    def test_signed_multiples_and_zero(self):
        case = CaseSpec(name="混合", stdin="5\n-7 0 14 2 4", expected="能被7整除的个数为: 2\n最大值: 14\n")
        anchor = {"计算与统计口径":"统计被7整除的个数"}
        result = _video_divisible_count(PythonTest(cases=[case]), anchor)[0]
        self.assertEqual(result.expected, "能被7整除的个数为: 3\n最大值: 14\n")
        self.assertEqual(result.raw_expected, case.expected)
        trusted = case.model_copy(update={"expected_source":"problem_sample"})
        self.assertEqual(_video_divisible_count(PythonTest(cases=[trusted]), anchor)[0].expected, case.expected)
        for extra in ("不含0", "排除负数", "且大于0"):
            self.assertIsNone(_video_divisible_count(PythonTest(cases=[case]),
                {"计算与统计口径":"统计被7整除的个数"+extra}))
