import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import get_settings
from app.services.fill_analysis import analyze_fill
from app.services.python_sandbox import PythonTest


class FillCounterfactualTests(unittest.TestCase):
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
