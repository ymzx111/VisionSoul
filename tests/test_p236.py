import unittest
from app.services.photo_fill import PhotoFill, _align_python_statements
from app.services.photo_cases import _closed_range_counts
from app.services.python_sandbox import PythonTest


class PhotoBaselineTests(unittest.TestCase):
    def test_joint_sync_requires_full_match(self):
        template = "n = 3\n___1___\n___2___\n    print(i)"
        old = {1:"x = n / 2",2:"for i in range(n):"}
        fill = PhotoFill("python",template,old,frozenset(),dict(old),frozenset(old))
        fixed = "n = 3\nx = n // 2\nfor i in range(n+1):\n    print(i)"
        result = _align_python_statements(fill,fixed)
        self.assertEqual(result.references,{1:"x = n // 2",2:"for i in range(n+1):"})
        self.assertEqual(result.answers,old)
        self.assertEqual(_align_python_statements(fill,fixed.replace("print(i)", "print(x)")).references,old)

    def test_ambiguous_end_preserves_endpoint_sensitive_case(self):
        anchor = {"输入来源与字段":"闭区间端点", "计算与统计口径":"统计三位水仙花数个数",
                  "异常与边界规则":"原答 range(a,b) 只覆盖到 b-1"}
        for source in ("model", "user"):
            test = PythonTest(cases=[dict(stdin=data,expected="个数: 0",expected_source=source)
                                     for data in ("300 400","300 370")])
            safe, ambiguous = _closed_range_counts(test,anchor)
            self.assertEqual(safe.expected,"个数: 2" if source=="model" else "个数: 0")
            self.assertEqual(ambiguous.expected,"个数: 0")
            self.assertEqual(ambiguous.expected_source,source)

    def test_initializer_is_not_a_single_probe(self):
        from unittest.mock import patch
        from app.services.fill_analysis import analyze_fill
        from app.services.python_sandbox import PythonCheck
        template = "___1___\n___2___\n___3___\n___4___"
        answers = {1:"x = -10**8",2:"y = 1+2",3:"z = y-1",4:"print(z+1)"}
        refs = {1:"x = -10**9",2:"y = 1+3",3:"z = y+1",4:"print(z)"}
        check = PythonCheck(status="passed", detail="ok")
        with patch("app.services.fill_analysis.run_python_sandbox",
                   return_value=PythonCheck(status="mismatch", detail="different")) as run:
            result = analyze_fill(None,"python",template,answers,refs,PythonTest(),max_runs=4,
                                  photo_lines=True,precomputed_corrected=("\n".join(refs.values()),check))
        self.assertEqual(run.call_count,4)
        self.assertEqual(result.report["blanks"][0]["classification"],"unverified")
        self.assertEqual([r["compared"] for r in result.report["runs"][-3:]],[[2],[3],[4]])
