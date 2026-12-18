import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import get_settings
from app.services.fill_analysis import analyze_fill
from app.services.photo_fill import same_c_video_program
from app.services.python_sandbox import PythonTest


class FillCounterfactualTests(unittest.TestCase):
    def test_video_size_guard_requires_matching_input_and_program(self):
        src = 'int main(){scanf("%d",&n);for(i=0;i<n;i++)scanf("%d",&a[i]);sum++;}'
        guarded = ('int main(){if(scanf("%d",&n)!=1 || n<1)return 1;'
                   'for(i=0;i<n;i++){if(scanf("%d",&a[i])!=1)return 1;}sum++;}')
        def sample(data):
            return PythonTest(cases=[{"name": "input", "stdin": data, "expected": "1"}])
        self.assertTrue(same_c_video_program(src, guarded, sample("2\n4 -1")))
        self.assertTrue(same_c_video_program(src.replace("sum++;", "for(i=0;i<n;i++)sum++;"),
                                            guarded.replace("sum++;", "for(i=0;i<n;i++){sum++;}"),
                                            sample("2\n4 -1")))
        for bad in ("0", "2\n3", "1\nx"):
            self.assertFalse(same_c_video_program(src, guarded, sample(bad)))
        for bad in (guarded.replace("sum++", "sum--"), guarded.replace("n<1", "n<3")):
            self.assertFalse(same_c_video_program(src, bad, sample("2\n4 -1")))

    def test_video_baseline_never_ignores_code_or_literal_changes(self):
        self.assertTrue(same_c_video_program("x++;", "  x++; // 填空题①", PythonTest()))
        for left, right in [('puts("//a");', 'puts("//b");'), ("i < n", "i <= n"),
                            ("#define X 1\nX", "#define X 1\n X")]:
            self.assertFalse(same_c_video_program(left, right, PythonTest()))

    def test_video_three_reversions_share_verified_delivery(self):
        from app.services.photo_fill import parse_photo_fill, verify_photo_fill
        from app.services.c_sandbox import run_c_sandbox
        from unittest.mock import patch

        settings = get_settings()
        if not settings.c_sandbox_compiler.is_file():
            self.skipTest("C WASI compiler is unavailable")
        template = '#include <stdio.h>\nint main(void) { printf("%d\\n%d\\n", /*[1]*/ + /*[2]*/, /*[3]*/); }\n'
        fill = parse_photo_fill(json.dumps(dict(language="c", template=template,
            answers={"1": "0", "2": "0", "3": "0"}, references={"1": "1", "2": "2", "3": "3"})))
        test = PythonTest(cases=[{"name": "two lines", "stdin": "", "expected": "3\n3\n"}])
        code = template.replace("/*[1]*/", "1").replace("/*[2]*/", "2").replace("/*[3]*/", "3")
        reply = "[文件名: main.c]\n" + "```c\n" + code + "```"
        with patch("app.services.fill_analysis.run_c_sandbox", wraps=run_c_sandbox) as runner:
            _, review = verify_photo_fill(settings, fill, test,
                lambda cases: runner(settings, code, "c", cases), "", video_reply=reply)
            self.assertEqual(runner.call_count, 5)
        evidence = review.view["evidence"]
        self.assertTrue(evidence["runs"][1]["reused"])
        self.assertEqual([r["classification"] for r in evidence["blanks"]], ["located"] * 3)

    def test_c_multiple_errors_on_one_output_line_are_located_by_reversion(self):
        settings = get_settings()
        if not settings.c_sandbox_compiler.is_file():
            self.skipTest("C WASI compiler is unavailable")
        template = '#include <stdio.h>\nint main(void) { printf("%d\\n", /*[1]*/ + /*[2]*/ + /*[3]*/); }\n'
        test = PythonTest(cases=[{"name": "same line", "stdin": "", "expected": "6\n"}])
        result = analyze_fill(settings, "c", template, {1: "0", 2: "0", 3: "0"},
                              {1: "1", 2: "2", 3: "3"}, test)
        self.assertEqual([row["classification"] for row in result.report["blanks"]], ["located"] * 3)
        self.assertEqual(len(result.report["runs"]), 5)
        self.assertEqual(result.report["runs"][1]["status"], "passed")

    def test_c_three_errors_across_two_output_lines_use_reversion(self):
        settings = get_settings()
        if not settings.c_sandbox_compiler.is_file():
            self.skipTest("C WASI compiler is unavailable")
        root = Path(__file__).resolve().parents[1]
        attempts = json.loads((root / "benchmark_c_fill" / "attempts_120.json").read_text(encoding="utf-8"))
        attempt = next(row for row in attempts if row["attempt_id"] == "C37-C")
        test = PythonTest(cases=[{"name": row["label"], "stdin": row["stdin"], "expected": row["expected"]}
                                 for row in attempt["cases"]])
        result = analyze_fill(settings, "c", attempt["template"],
                              {int(k): v for k, v in attempt["answers"].items()},
                              {int(k): v for k, v in attempt["references"].items()}, test)
        located = {row["id"] for row in result.report["blanks"] if row["classification"] == "located"}
        self.assertEqual(located, {1, 2, 4})
        self.assertLessEqual(len(result.report["runs"]), 5)


if __name__ == "__main__":
    unittest.main()
