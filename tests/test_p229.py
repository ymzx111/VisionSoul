import unittest

from app.services.photo_fill import PhotoFill, _aligned_c_refs, extract_photo_fill
from app.services.photo_cases import review_integer_cases
from app.services.python_sandbox import PythonTest
from test_p225 import review


class CrossReplayTests(unittest.TestCase):
    def test_consecutive_slots(self):
        fill = PhotoFill("c", "int main() {\n/*[1]*/\n/*[2]*/\n}",
                         {1: "a += b;", 2: "b--;"}, frozenset(),
                         {1: "a += b;", 2: "b++;"}, frozenset({1, 2}))
        code = "int main() {\n a += c; // corrected\n b++;\n}"
        self.assertEqual(_aligned_c_refs(fill, code)[1], "a += c;")
        self.assertEqual(fill.answers[1], "a += b;")
        self.assertEqual(_aligned_c_refs(fill, code+ "\n"+code), fill.references)

    def test_duplicate_blocks(self):
        block = '[图片填空]{"language":"c","template":"int main(){ /*[1]*/ }","answers":{"1":"return 1;"},"references":{"1":"return 0;"}}'
        self.assertIsNone(extract_photo_fill(block+"\n"+block)[1])
        self.assertIsNotNone(extract_photo_fill('[图片填空]{broken}\n'+block)[1])

    def test_samples(self):
        for rule, data, expected, probe in [
            ("统计闭区间内奇数个数", "2 9", "奇数个数: 4", "奇数个数: 3"),
            ("主对角线求和与最大行和", "2\n1 2\n3 4", "对角线: 5 最大行和: 7", "对角线: 6 最大行和: 7"),
        ]:
            for source in ("model", "user"):
                case = dict(stdin=data, expected=expected, expected_source=source)
                test = PythonTest(cases=[case, case])
                cases = review_integer_cases("```visionsoul-cases\n[]\n```", test, {"计算与统计口径": rule})[1].cases
                self.assertEqual(len(cases), 3 if source == "model" else 2)
                self.assertEqual(cases[-1].expected, probe if source == "model" else expected)

    def test_intersection(self):
        rule = "取两个列表的交集并去重，按数值升序"
        self.assertEqual(review(rule, "9 3 3 10\n10 3", "")[0].expected, "3 10")
        self.assertEqual(review(rule, "1\n1", "", source="user")[0].expected, "")

    def test_retained_python(self):
        from app.services.photo_fill import annotate_retained_python
        reply = "```python\nprint(1)\n```"
        result = annotate_retained_python(reply, {"计算与统计口径": "常量\nprint(2)"})
        self.assertIn("# 计算与统计口径：常量 print(2)\nprint(1)", result)
        self.assertEqual(annotate_retained_python(reply, None), reply)

    def test_language_from_matching_main_only(self):
        block = '[图片填空]{"template":"int main(){ /*[1]*/ }","answers":{"1":"return 1;"},"references":{"1":"return 0;"}}'
        self.assertIsNone(extract_photo_fill(block)[1])
        self.assertIsNone(extract_photo_fill(block+"\n```c\nint main(){ return 0; }\n```")[1])
