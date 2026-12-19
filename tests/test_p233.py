import unittest

from app.services.photo_cases import _max_row_cases, _filtered_average
from app.services.photo_fill import PhotoFill, _remove_extra_read, _align_python_statements
from app.services.python_sandbox import PythonTest


class SafeDelivery(unittest.TestCase):
    def test_original_read(self):
        f = PhotoFill("c","",{1:"n"},frozenset(),{1:"n"},frozenset({1}))
        original = 'int main(){\nscanf("%d", &n);\nreturn n;\n}'
        extra = original.replace('return n;', 'if (scanf("%d", &n) != 1) return 1;\nreturn n;')
        self.assertEqual(_remove_extra_read(f,extra,original),original)
        self.assertIsNone(_remove_extra_read(f,extra,extra))
        self.assertIsNone(_remove_extra_read(f,extra,original.replace("return n","return 0")))

    def test_independent_row_sum(self):
        anchor = {"计算与统计口径":"逐行求和，取元素之和最大的行，并列时保留首次达到最大值的行","输入样例结构":"首行两列，后续每行 c 列"}
        for source in ("model","user"):
            test = PythonTest(cases=[dict(stdin="3 2\n-1 -2\n1 2\n0 3", expected="第3行 和:3", expected_source=source)])
            case, = _max_row_cases(test,anchor)
            self.assertEqual(case.expected,"第2行 和:3" if source=="model" else "第3行 和:3")
            self.assertEqual(case.raw_expected,"第3行 和:3")

    def test_comment_ref(self):
        f = PhotoFill("python","___1___\nprint(x)",{1:"x = 1"},frozenset(),{1:"# 初值"},frozenset({1}))
        self.assertEqual(_align_python_statements(f,"x = 1\nprint(x)").references[1],"x = 1")
        self.assertEqual(_align_python_statements(f,"x = 2\nprint(x)").references[1],"# 初值")

    def test_average(self):
        test = PythonTest(cases=[dict(stdin="2 4 6",expected="偶数个数: 3\n平均值: 4.0",expected_source="model")])
        cases = _filtered_average(test,{"输入来源与字段":"一行空格分隔的整数","计算与统计口径":"筛出所有偶数，统计个数并求平均值，保留1位小数"})
        self.assertEqual(cases[-1].expected,"偶数个数: 3\n平均值: 2.7")
