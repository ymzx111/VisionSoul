import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
from app.services.photo_fill import PhotoFill, check_comment_rows, _align_python_statements
from app.services.photo_cases import review_integer_cases
from app.services.python_sandbox import PythonTest
from test_p225 import review


class PythonReplay(unittest.TestCase):
    def test_vowel_alias(self):
        for prefix, expected in [("忽略大小写", "3"), ("区分大小写", "1")]:
            cases = review(f"单词首字母属于aeiou（{prefix}）", "Ant egg Orange", "元音开头: 1")
            self.assertEqual(cases[0].expected, "元音开头: "+expected)

    def test_average_probe(self):
        anchor = {"计算与统计口径":"筛选所有偶数的个数与平均值，保留1位小数", "输入来源与字段":"一行整数"}
        for source in ("model", "user"):
            test = PythonTest(cases=[dict(stdin="2 4 6",expected="偶数个数: 3\n平均值: 4.0",expected_source=source)])
            cases = review_integer_cases("```visionsoul-cases\n[]\n```",test,anchor)[1].cases
            self.assertEqual(len(cases), 2 if source=="model" else 1)
            if source=="model":
                self.assertTrue(cases[-1].expected.endswith("2.7"))

    def test_reference_indent_once(self):
        f = PhotoFill("python","if x:\n    ___1___",{1:"x=1"},frozenset(),{1:"    x=2"},frozenset({1}))
        self.assertEqual(_align_python_statements(f, "if x:\n    x=2").references[1], "x=2")

    @patch("app.services.images.find_image", return_value=("example", "image/png"))
    def test_indentation_evidence(self, found):
        f = PhotoFill("python","a=0\nb=1\nfor i in items:\n    if i:\n        ___1___\nprint(a)\nprint(b)",
                      {1:"a+=1"},frozenset(),{1:"a+=1"},frozenset({1}))
        for x, expected in [(40,"    a+=1"),(60,"a+=1"),(49,"a+=1")]:
            im = Image.new("L",(200,180),255)
            for i,start in enumerate([20,20,20,40,x,20,20]):
                ImageDraw.Draw(im).rectangle((start,i*20,start+40,i*20+10),fill=0)
            with patch("PIL.Image.open",return_value=im):
                result=check_comment_rows(f,"example",None)
                self.assertEqual(result.answers[1],expected)
