import unittest

from app.services.photo_cases import _closed_range_counts
from app.services.photo_fill import _unwrap_repeated_source_header
from app.services.python_sandbox import PythonTest
from app.services.source_files import parse_generated_code_or_infer


class DeliveryRegression(unittest.TestCase):
    def test_named_header(self):
        for lang, ext, body in [("python","py","print(1)"), ("c","c","int main(){return 0;}")]:
            head = f"[文件名: main.{ext}]\n```{lang}\n"
            text = head + f"[语言: {lang}]\n" + head + body + "\n```"
            fixed = _unwrap_repeated_source_header(text)
            self.assertEqual(parse_generated_code_or_infer(fixed)[1].strip(), body)
            self.assertEqual(_unwrap_repeated_source_header(fixed), fixed)

    def test_leave_ambiguous_headers_alone(self):
        head = "[文件名: main.py]\n```python\n"
        for inner in ["[文件名: other.py]\n```python", "```c", "print(1)\n```python"]:
            text = head + inner + "\nprint(2)\n```"
            self.assertEqual(_unwrap_repeated_source_header(text), text)

    def test_probe(self):
        for source in ("model", "user"):
            test = PythonTest(cases=[dict(stdin=data, expected=f"奇数个数: {n}\n", expected_source=source)
                                     for data, n in [("1 6",3), ("7 -2",5)]])
            rule = "闭区间 [a,b] 内奇数个数，包含端点"
            anchor = {"计算与统计口径":rule, "异常与边界规则":"逆序时交换"}
            result = _closed_range_counts(test, anchor)
            self.assertEqual(len(result), 3 if source=="model" else 2)
            if source=="model":
                self.assertEqual(result[-1].stdin.strip(), "-2 6")
                self.assertEqual(result[-1].expected, "奇数个数: 4\n")
            for extra in ("，不含上限", "且是质数"):
                self.assertIsNone(_closed_range_counts(test, {"计算与统计口径":rule+extra}))
