from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import Settings, get_settings
from app.main import app
from app.services.code_reruns import source_snapshot
from app.services.deepseek import ModelReply
from app.services.fill_analysis import filled_source, site_blanks, template_blanks
from app.services.local_ide import viewer_started


TEMPLATE = """#include <stdio.h>
int main(void) {
    int a[5];
    int *p = /*[1]*/;
    for (int i = 0; i < 5; ++i) {
        if (scanf("%d", /*[2]*/) != 1) return 1;
    }
    for (int end = 4; end > 0; --end) {
        for (int i = 0; /*[3]*/; ++i) {
            if (/*[4]*/) {
                int tmp = *(p + i);
                *(p + i) = *(p + i + 1);
                *(p + i + 1) = tmp;
            }
        }
    }
    for (int i = 0; i < 5; ++i) {
        printf("%d%c", /*[5]*/, i == 4 ? '\\n' : ' ');
    }
    return 0;
}
"""
EXPECTED = {1: "a", 2: "p + i", 3: "i < end", 4: "*(p + i) < *(p + i + 1)", 5: "*(p + i)"}
ANSWERS = {**EXPECTED, 2: "p + / i", 3: "i < end - 1"}
REQUEST = {
    "language": "c", "template": TEMPLATE, "answers": ANSWERS, "references": EXPECTED,
    "cases": [
        {"name": "递增触及末项", "stdin": "1 2 3 4 5\n", "expected": "5 4 3 2 1\n"},
        {"name": "负数和重复值", "stdin": "-3 5 5 0 -1\n", "expected": "5 5 0 -1 -3\n"},
    ],
}


class FillAnalysisTests(unittest.TestCase):
    def test_alternative_single_fixes_do_not_claim_a_unique_wrong_blank(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___)\n",
                   "answers": {1: "0", 2: "0"}, "references": {1: "1", 2: "1"},
                   "cases": [{"stdin": "", "expected": "1"}]}
        with self.http() as client:
            result = client.post("/api/fill-analysis/run", json=request).json()
        self.assertEqual(len(result["runs"]), 3)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["candidate", "candidate"])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["candidate", "candidate"])
        self.assertTrue(all(card["verdict"] == "待核对候选" for card in result["review_view"]["cards"]))
        self.assertTrue(all("无法唯一归因" in card["reason"] for card in result["review_view"]["cards"]))

    def test_four_coupled_logic_blanks_stay_conservative_within_five_run_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___ + ___4___)\n",
                   "answers": {1: "0", 2: "0", 3: "0", 4: "0"},
                   "references": {1: "1", 2: "1", 3: "1", 4: "1"},
                   "cases": [{"stdin": "", "expected": "4"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["待核对候选", "待核对候选", "待核对候选", "未验证"])

    def test_partial_references_keep_unreferenced_blanks_unverified(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___)\n",
                   "answers": {1: "0", 2: "0", 3: "0"},
                   "references": {1: "1"},
                   "cases": [{"stdin": "", "expected": "1"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["located", "unverified", "unverified"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["single", "unverified", "unverified"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["已定位单空", "未验证", "未验证"])

    def test_mixed_single_and_coupled_logic_blanks_stay_distinct_within_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        template = "n = int(input())\nif n < 0:\n    print(___1___)\nelse:\n    print(___2___ + ___3___)\n"
        request = {"language": "python", "template": template,
                   "answers": {1: "0", 2: "0", 3: "0"},
                   "references": {1: "-1", 2: "1", 3: "2"},
                   "cases": [{"name": "负数分支", "stdin": "-2", "expected": "-1"},
                             {"name": "正数分支", "stdin": "2", "expected": "3"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertLessEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["located", "candidate", "candidate"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["single", "combination", "combination"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["已定位单空", "组合候选", "组合候选"])

    def test_c_five_blank_demo_three_right_two_wrong_locates_both_logic_errors(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        template = (
            "#include <stdio.h>\nint main(void) {\n"
            "    int a[5];\n"
            "    int *p = /*[1]*/;\n"
            "    for (int i = 0; i < 5; ++i) {\n"
            '        if (scanf("%d", /*[2]*/) != 1) return 1;\n'
            "    }\n"
            "    int sum = 0;\n"
            "    int best = /*[3]*/;\n"
            "    for (int i = 0; /*[4]*/; ++i) {\n"
            "        if (*(p + i) > 0) sum += *(p + i);\n"
            "        if (/*[5]*/) best = *(p + i);\n"
            "    }\n"
            '    printf("SUM %d MAX %d\\n", sum, best);\n'
            "    return 0;\n"
            "}\n"
        )
        references = {1: "a", 2: "p + i", 3: "*p", 4: "i < 5", 5: "*(p + i) > best"}
        answers = {**references, 4: "i < 4", 5: "*(p + i) < best"}
        request = {
            "language": "c",
            "template": template,
            "task_note": "指针遍历 5 个整数，统计正数之和并求最大值",
            "answers": answers,
            "references": references,
            "cases": [
                {"name": "用例 1", "stdin": "5 5 5 5 5\n", "expected": "SUM 25 MAX 5\n"},
                {"name": "用例 2", "stdin": "1 3 5 2 -1\n", "expected": "SUM 11 MAX 5\n"},
            ],
        }
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        model.assert_not_called()
        result = response.json()
        self.assertEqual(len(result["runs"]), 4)
        self.assertEqual(result["runs"][-1]["status"], "passed")
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["matches", "matches", "matches", "located", "located"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["matches", "matches", "matches", "single", "single"])
        view = result["review_view"]
        self.assertEqual(view["passed"], [1, 2, 3])
        self.assertEqual([(card["id"], card["verdict"]) for card in view["cards"]],
                         [(4, "已定位单空"), (5, "已定位单空")])

    def test_extract_photo_fill_accepts_colon_multiline_json_uppercase_lang_and_omitted_uncertain(self):
        from app.services.photo_fill import extract_photo_fill
        reply = (
            "[图片填空]：\n"
            "{\n"
            '  "language": "C",\n'
            '  "template": "int main(void) { return /*[1]*/; }",\n'
            '  "answers": {"1": "1"},\n'
            '  "references": {"1": "0"}\n'
            "}\n"
            "[文件名: main.c]\n```c\nint main(void) { return 0; }\n```\n"
        )
        cleaned, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.language, "c")
        self.assertEqual(fill.answers, {1: "1"})
        self.assertEqual(fill.references, {1: "0"})
        self.assertNotIn("[图片填空]", cleaned)

        fenced_reply = (
            "[图片填空]\n```json\n"
            '{"language":"C","template":"int a = /* [1] */; int b = /* [2] */;",'
            '"answers":{"[1]":0,"空2":0},"references":{"1":"0","2":"0"}}\n'
            "```\n[文件名: main.c]\n```c\nint a = 0; int b = 0;\n```\n"
        )
        cleaned2, fill2, detected2 = extract_photo_fill(fenced_reply)
        self.assertTrue(detected2)
        self.assertIsNotNone(fill2)
        self.assertIsNone(fill2.problem)
        self.assertEqual(fill2.answers, {1: "0", 2: "0"})
        self.assertNotIn("[图片填空]", cleaned2)

        alt_markers_reply = (
            '[图片填空]{"version":2,"language":"c","visible_ids":[1,2,3],'
            '"template":"int a = _____(1)_____;\\nint b = /* (2) */;\\nint c = (3)____;\\n",'
            '"answers":{"1":"0","2":"1","3":"2"},"uncertain":[],"references":{"1":"0","2":"0","3":"0"},'
            '"anchors":{"1":{"line":1,"text":"int a = _____(1)_____;"},"2":{"line":2,"text":"int b = /* (2) */;"},"3":{"line":3,"text":"int c = (3)____;"}}}\n'
            "[文件名: main.c]\n```c\nint a = 0;\nint b = 0;\nint c = 0;\n```\n"
        )
        cleaned3, fill3, detected3 = extract_photo_fill(alt_markers_reply)
        self.assertTrue(detected3)
        self.assertIsNotNone(fill3)
        self.assertIsNone(fill3.problem)
        self.assertEqual(fill3.answers, {1: "0", 2: "1", 3: "2"})
        self.assertFalse(fill3.uncertain)
        self.assertNotIn("[图片填空]", cleaned3)

    def test_logic_blanks_locate_independent_case_effects_within_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": 'n=int(input())\nif n < 0:\n print(___1___)\nelse:\n print(___2___)\n',
                   "answers": {1: "0", 2: "0"}, "references": {1: "-1", 2: "1"},
                   "cases": [{"name": "负数分支", "stdin": "-2", "expected": "-1"},
                             {"name": "正数分支", "stdin": "2", "expected": "1"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertLessEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["located", "located"])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["single", "single"])
        self.assertEqual([row["recovered_cases"] for row in result["blanks"]], [[0], [1]])
        self.assertTrue(all(card["verdict"] == "已定位单空" for card in result["review_view"]["cards"]))

    def test_logic_three_blank_combination_is_candidate_not_three_unique_errors(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___)\n",
                   "answers": {1: "0", 2: "0", 3: "0"}, "references": {1: "1", 2: "1", 3: "1"},
                   "cases": [{"stdin": "", "expected": "3"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual(result["runs"][-1]["compared"], [1, 2, 3])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["combination"] * 3)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["candidate"] * 3)
        self.assertIn("组合候选", result["review_view"]["summary"])

    def test_compact_review_aggregates_three_errors_and_keeps_evidence(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        template = ('#include <stdio.h>\nint main(void) {\n'
                    '    int a[3] = {2, -1, 4};\n    int *p = /*[1]*/;\n'
                    '    int total = /*[2]*/;\n    for (int i = 0; /*[3]*/; ++i) {\n'
                    '        total += /*[4]*/;\n    }\n    printf("%d\\n", /*[5]*/);\n    return 0;\n}\n')
        request = {"language": "c", "template": template,
                   "answers": {1: "a", 2: "0 +", 3: "i < / 3", 4: "*(p + / i)", 5: "total"},
                   "references": {1: "a", 2: "0", 3: "i < 3", 4: "*(p + i)", 5: "total"},
                   "cases": [{"stdin": "", "expected": "5\n"}]}
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        view = result["review_view"]
        self.assertEqual(view["passed"], [1, 5])
        self.assertEqual([card["id"] for card in view["cards"]], [2, 3, 4])
        self.assertEqual([card["classification"] for card in view["cards"]], ["located"] * 3)
        self.assertIn("第 [2][3][4] 空已实测判错", view["summary"])
        self.assertIn("对照修正后用例通过", view["summary"])
        self.assertNotIn("EXP-", json.dumps(view["cards"], ensure_ascii=False))
        self.assertNotIn("试跑 1", view["summary"])
        self.assertIn("试跑 1", view["details"])
        self.assertIn("error:", view["details"])
        self.assertEqual(view["evidence"]["runs"], result["runs"])
        self.assertEqual(view["evidence"]["runs"][-1]["cases"][0]["actual"], "5\n")
        model.assert_not_called()
        from app.services import python_result_window as window
        import tkinter as tk
        from tkinter import ttk
        root = tk.Tk()
        root.withdraw()
        try:
            tabs = ttk.Notebook(root)
            page = window.add_compact_review(tabs, view)
            panel = next(child for child in page.winfo_children()
                         if any(isinstance(item, tk.Text) for item in child.winfo_children()))
            text = next(item for item in panel.winfo_children() if isinstance(item, tk.Text))
            self.assertEqual(text.tag_cget("detail", "elide"), "1")
            footer = page.winfo_children()[1]
            toggle = next(item for item in footer.winfo_children() if isinstance(item, ttk.Checkbutton))
            toggle.invoke()
            self.assertEqual(text.tag_cget("detail", "elide"), "0")
            toggle.invoke()
            self.assertEqual(text.tag_cget("detail", "elide"), "1")
        finally:
            root.destroy()

    def setUp(self):
        directory = TemporaryDirectory(prefix="visionsoul-fill-test-")
        self.addCleanup(directory.cleanup)
        self.settings = Settings(_env_file=None, local_source_workspace=Path(directory.name) / "workspace")
        self.origin = "http://127.0.0.1:8765"
        overrides = patch.dict(app.dependency_overrides, {get_settings: lambda: self.settings})
        overrides.start()
        self.addCleanup(overrides.stop)
        self.enterContext(patch("app.services.local_ide.open_source_editor"))
        self.viewer = self.enterContext(patch("app.services.local_ide.show_sandbox_result", return_value=True))

    def http(self):
        async def local(scope, receive, send):
            await app({**scope, "client": ("127.0.0.1", 40000)}, receive, send)
        return TestClient(local, base_url=self.origin, headers={"Origin": self.origin})

    def test_c_five_blanks_map_compiler_and_logic_errors(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=REQUEST)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        by_id = {item["id"]: item for item in result["blanks"]}
        self.assertEqual(result["submission"]["language"], "c")
        self.assertRegex(result["submission"]["id"], r"^[a-f0-9]{32}$")
        self.assertEqual([by_id[i]["status"] for i in range(1, 6)],
                         ["matches", "suspect", "suspect", "matches", "matches"])
        self.assertEqual([by_id[i]["classification"] for i in range(1, 6)],
                         ["matches", "located", "located", "matches", "matches"])
        self.assertEqual(by_id[2]["answer"], "p + / i")
        self.assertEqual([run["number"] for run in result["runs"]], [1, 2, 3])
        self.assertIn(0, by_id[2]["evidence_runs"])
        self.assertIn("落在本空", by_id[2]["analysis"])
        self.assertIn("i < end", by_id[3]["hint"])
        self.assertIn("EXP-POINTER-BOUND", {hit["id"] for hit in by_id[3]["experiences"]})
        self.assertEqual([(run["changed"], run["status"]) for run in result["runs"]],
                         [([], "failed"), ([2], "mismatch"), ([2, 3], "passed")])
        self.assertEqual(result["runs"][1]["cases"][0]["actual"], "4 3 2 1 5\n")
        model.assert_not_called()
        self.viewer.assert_called_once()
        (target, original), desktop = self.viewer.call_args
        self.assertTrue(result["desktop"]["opened"])
        self.assertEqual(str(target), result["desktop"]["source_path"])
        self.assertEqual((original.status, original.phase), ("failed", "compile"))
        self.assertEqual(list(map(list, desktop["wrong_explanation"])), result["wrong_explanation"])
        self.assertEqual([heading for heading, _ in desktop["fill_outline"]], ["题意与整体思路", "代码流程"])
        self.assertNotIn("explanation", desktop)
        self.assertEqual(len(desktop["wrong_explanation"]), 4)
        self.assertIn("预期 5 4 3 2 1｜实际 4 3 2 1 5", desktop["wrong_explanation"][0][1])
        self.assertIn("EXP-POINTER-BOUND", desktop["wrong_explanation"][2][1])
        self.assertIn("试跑 1 · 原始作答", desktop["wrong_explanation"][0][1])
        self.assertIn("本轮用例符合预期 [1]、[4]、[5]", desktop["wrong_explanation"][0][1])
        saved = target.read_text(encoding="utf-8-sig")
        self.assertIn("p + / i", saved)
        self.assertEqual(source_snapshot(desktop["run_id"])[0], saved)
        print("five_blank_summary", json.dumps({
            "elapsed_ms": result["elapsed_ms"],
            "runs": [(run["status"], run["elapsed_ms"]) for run in result["runs"]],
            "diagnostic": result["runs"][0]["diagnostic"].splitlines()[0],
        }, ensure_ascii=False))

    def test_python_without_reference_keeps_uncompared_candidates(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "a = ___1___\nb = ___2___\nprint(a + b)\n",
                   "answers": {1: "1", 2: "1"}, "cases": [{"stdin": "", "expected": "4\n"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual([item["status"] for item in result["blanks"]], ["not_compared", "not_compared"])
        self.assertEqual([item["classification"] for item in result["blanks"]], ["unverified", "unverified"])
        self.assertEqual(len(result["runs"]), 1)
        locations = result["wrong_explanation"][0][1]
        self.assertIn("未验证", locations)
        self.assertNotIn("待核对候选", locations)
        self.assertIn("[1]（第 1 行）", locations)
        self.assertIn("[2]（第 2 行）", locations)
        self.assertIn("预期 4｜实际 2", locations)
        self.assertNotIn("[1]", result["wrong_explanation"][2][1])

    def test_no_output_c_failure_preserves_run_stage_and_exit_code(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        request = {"language": "c", "template": "int main(void) { return /*[1]*/; }\n",
                   "answers": {1: "7"}, "cases": [{"stdin": "", "expected": ""}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        case = result["runs"][0]["cases"][0]
        self.assertEqual((case["phase"], case["exit_code"], case["actual"]), ("run", 7, ""))
        self.assertIn("运行阶段｜退出码 7", result["wrong_explanation"][0][1])
        self.assertEqual(result["blanks"][0]["status"], "not_compared")

    def test_long_output_keeps_first_difference_and_quoted_markers_are_literal(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        prefix = "A" * 1250 + "___2___"
        request = {"language": "python", "template": 'print("A" * 1250 + "___2___" + ___1___)\n',
                   "answers": {1: '"X"'}, "cases": [{"stdin": "", "expected": prefix + "Y\n"}]}
        self.viewer.return_value = False
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        model.assert_not_called()
        result = response.json()
        self.assertFalse(result["desktop"]["opened"])
        self.assertEqual([blank["id"] for blank in result["blanks"]], [1])
        diff = result["runs"][0]["cases"][0]["difference"]
        self.assertEqual((diff["line"], diff["column"]), (1, len(prefix) + 1))
        self.assertIn("【X】", diff["actual"])
        self.assertIn("【Y】", diff["expected"])
        self.assertIn("首个差异", result["wrong_explanation"][0][1])

    def test_sandbox_and_unasserted_runs_are_labeled_without_coupling(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "print(input(), ___1___)\n",
                   "answers": {1: "1"}, "cases": [{"stdin": "", "expected": "x 1\n"}]}
        with self.http() as client:
            missing_input = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(missing_input["blanks"][0]["status"], "awaiting_input")
            self.assertEqual(missing_input["blanks"][0]["classification"], "unverified")
            request["cases"] = [{"stdin": "x\n", "expected": None}]
            unasserted = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(unasserted["blanks"][0]["status"], "ran")
            self.assertEqual(unasserted["blanks"][0]["classification"], "unverified")
            with patch.dict(app.dependency_overrides, {get_settings: lambda: self.settings.model_copy(
                    update={"python_sandbox_runtime": self.settings.local_source_workspace / "missing"})}):
                unavailable = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(unavailable["blanks"][0]["status"], "unavailable")
            self.assertEqual(unavailable["blanks"][0]["classification"], "unverified")

    def test_independent_compiler_diagnostics_map_to_each_blank(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        request = {"language": "c", "template": "int main(void) {\n int a = 0 + /*[1]*/;\n int b = 0 + /*[2]*/;\n return a + b;\n}\n",
                   "answers": {1: "/ 1", 2: "/ 2"}, "references": {1: "0", 2: "0"},
                   "cases": [{"stdin": "", "expected": ""}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual([(site["line"], site["blanks"]) for site in result["runs"][0]["diagnostics"]], [(2, [1]), (3, [2])])
        self.assertEqual([blank["comparison_runs"] for blank in result["blanks"]], [[1], [2]])
        self.assertEqual(result["runs"][-1]["status"], "passed")
        self.assertIn("第 2 行", result["wrong_explanation"][2][1])
        self.assertIn("第 3 行", result["wrong_explanation"][2][1])

    def test_joint_comparison_uses_fifth_run_and_reports_uncompared_blanks(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "print(___1___ * ___2___ + 0 * (___3___ + ___4___))\n",
                   "answers": {1: "2", 2: "2", 3: "0", 4: "0"}, "references": {1: "3", 2: "3", 3: "1", 4: "1"},
                   "cases": [{"stdin": "", "expected": "9\n"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual((result["runs"][-1]["compared"], result["runs"][-1]["status"]), ([1, 2], "passed"))
        self.assertEqual([blank["status"] for blank in result["blanks"]], ["coupled", "coupled", "unresolved", "not_compared"])
        self.assertEqual([blank["classification"] for blank in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([blank["comparison_runs"] for blank in result["blanks"]], [[1, 4], [2, 4], [3], []])

    def test_multiline_answer_maps_later_column_and_duplicate_ids_are_rejected(self):
        template = "x=___1___; y=___2___"
        blanks = template_blanks(template)
        source, spans = filled_source(template, blanks, {1: "1\n", 2: "?"})
        self.assertEqual(site_blanks(source, spans, 2, 5), ([2], True))
        with self.assertRaisesRegex(ValueError, "重复"):
            template_blanks("/*[3]*/ ___3___")
        python_text = "s = '''___2___'''\n# ___3___\nx = ___1___"
        self.assertEqual([blank.id for blank in template_blanks(python_text, "python")], [1])
        c_text = r'puts("\"/*[2]*/"); // ___3___' + "\nint a = /*[1]*/;"
        self.assertEqual([blank.id for blank in template_blanks(c_text, "c")], [1])

    def test_viewer_process_without_ready_message_reports_startup_failure(self):
        with subprocess.Popen([sys.executable, "-B", "-c", "raise SystemExit(7)"], stdout=subprocess.PIPE) as viewer:
            self.assertFalse(viewer_started(viewer))
            self.assertEqual(viewer.wait(), 7)

    def test_tk_fill_and_complete_explanation_keep_four_ordered_tabs(self):
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError:
            self.skipTest("Tk is optional")
        from app.services import python_result_window as window

        common = {"name": "sample.c", "language": "C", "editor_path": "sample.c",
                  "status": "passed", "case_source": "model", "detail": "",
                  "stdout": "", "stderr": "", "case_results": [], "run_id": "test", "origin": self.origin}
        for fill in (True, False):
            with self.subTest(fill=fill):
                try:
                    root = tk.Tk()
                except tk.TclError:
                    self.skipTest("Tk requires a desktop")
                root.withdraw()
                extra = ({"wrong_explanation": [("实测", "试跑 1 · 通过")],
                          "fill_outline": [("代码流程", "输入、计算、输出")]}
                         if fill else {"explanation": ["思路", "代码", "样例", "易错点"]})
                payload = BytesIO(json.dumps({**common, **extra}).encode())
                try:
                    with (patch.object(window.tk, "Tk", return_value=root), patch.object(window, "arrange"),
                          patch.object(window, "sys", SimpleNamespace(stdin=SimpleNamespace(buffer=payload), stdout=None)),
                          patch.object(root, "mainloop")):
                        window.main()
                    tabs = next(child for child in root.winfo_children() if isinstance(child, ttk.Notebook))
                    selected = root.nametowidget(tabs.select())
                    labels = [tabs.tab(tab, "text") for tab in tabs.tabs()]
                    if fill:
                        self.assertEqual(labels, ["AI 自测", "手动试跑", "整题讲解", "错题讲解"])
                        self.assertEqual(tabs.tab(selected, "text"), "错题讲解")
                        toolbar, content = selected.winfo_children()
                        report = next(child for child in content.winfo_children() if isinstance(child, tk.Text))
                        self.assertNotIn("代码流程", report.get("1.0", "end"))
                        explanation = root.nametowidget(tabs.tabs()[2])
                        panel = explanation.winfo_children()[1]
                        outline = next(child for child in panel.winfo_children() if isinstance(child, tk.Text))
                        self.assertIn("代码流程", outline.get("1.0", "end"))
                        self.assertIn("输入、计算、输出", outline.get("1.0", "end"))
                    else:
                        self.assertIn("整题讲解", labels)
                        self.assertEqual(tabs.tab(selected, "text"), "整题讲解")
                finally:
                    root.destroy()

    def test_transcription_requests_one_model_call_and_keeps_draft_editable(self):
        with (self.http() as client,
              patch("app.api.routes.fill_analysis.image_part", return_value={"type": "image_url"}),
              patch("app.api.routes.fill_analysis.DeepSeekClient") as model):
            model.return_value.complete.return_value = ModelReply(
                answer='{"template":"int n = /*[1]*/;","note":"请核对原图"}', model="fixture")
            response = client.post("/api/fill-analysis/template", json={"language": "c", "image_ids": ["a" * 32]})
            rejected = client.post("/api/fill-analysis/run", json=REQUEST, headers={"Origin": "http://example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["template"], "int n = /*[1]*/;")
        self.assertEqual(rejected.status_code, 403)
        model.return_value.complete.assert_called_once()


    def test_c_five_blank_photo_fill_and_missing_signal(self):
        """验证 5 空 C 题（含字符串参数空位）解析与归因，以及漏标检测生效。"""
        from app.services.fill_analysis import analyze_fill
        from app.services.photo_fill import extract_photo_fill, looks_like_missing_photo_fill

        template = (
            "#include <stdio.h>\n"
            "int main(void)\n"
            "{\n"
            "    int a, b;\n"
            '    scanf("%d%d", &a, &b);\n'
            "    if (/*[1]*/)\n"
            "    {\n"
            '        printf("%d\\n", /*[2]*/);\n'
            "    }\n"
            "    else if (/*[3]*/)\n"
            "    {\n"
            '        printf("%d\\n", /*[4]*/);\n'
            "    }\n"
            "    else\n"
            "    {\n"
            '        printf("/*[5]*/\\n");\n'
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        answers = {1: "a < b", 2: "a", 3: "a > b", 4: "a", 5: "相等"}
        references = {1: "a < b", 2: "b", 3: "a > b", 4: "a", 5: "相等"}
        payload = json.dumps({
            "version": 2,
            "language": "c",
            "template": template,
            "visible_ids": [1, 2, 3, 4, 5],
            "answers": {str(k): v for k, v in answers.items()},
            "uncertain": [],
            "references": {str(k): v for k, v in references.items()},
            "anchors": {
                "1": {"line": 6, "text": "    if (/*[1]*/)"},
                "2": {"line": 8, "text": '        printf("%d\\n", /*[2]*/);'},
                "3": {"line": 10, "text": "    else if (/*[3]*/)"},
                "4": {"line": 12, "text": '        printf("%d\\n", /*[4]*/);'},
                "5": {"line": 16, "text": '        printf("/*[5]*/\\n");'},
            },
        }, ensure_ascii=False)
        reply = (
            "[图片填空]" + payload + "\n[文件名: main.c]\n```c\n"
            "#include <stdio.h>\nint main(void)\n{\n    int a, b;\n"
            '    scanf("%d%d", &a, &b);\n    if (a < b)\n    {\n        printf("%d\\n", b);\n    }\n'
            '    else if (a > b)\n    {\n        printf("%d\\n", a);\n    }\n'
            '    else\n    {\n        printf("相等\\n");\n    }\n    return 0;\n}\n```'
        )
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.numbers, frozenset({1, 2, 3, 4, 5}))
        self.assertEqual(fill.answers[5], '"相等\\n"')

        from app.services.python_sandbox import PythonTest
        analysis = analyze_fill(
            self.settings,
            "c",
            fill.template,
            fill.answers,
            fill.references,
            PythonTest(cases=(
                {"name": "a小于b", "stdin": "3 8\n", "expected": "8\n"},
                {"name": "a大于b", "stdin": "10 4\n", "expected": "10\n"},
                {"name": "相等", "stdin": "5 5\n", "expected": "相等\n"},
            )),
        )
        self.assertEqual(analysis.report["status"], "mismatch")
        wrong_ids = [item["id"] for item in analysis.report["blanks"] if item["classification"] == "located"]
        self.assertEqual(wrong_ids, [2])
        self.assertTrue(any("2" in title or "2" in body for title, body in analysis.review))

        self.assertTrue(looks_like_missing_photo_fill("if (a < b) // 填 1\n", ""))
        self.assertTrue(looks_like_missing_photo_fill("题面 5 个空对应的是直接使用 else", ""))
        self.assertFalse(looks_like_missing_photo_fill("int main(void) { return 0; }", "请帮我写一个求和程序"))

        # 验证裸下划线模板与「填空1」等中文键名也能正常解析。
        bare_payload = json.dumps({
            "language": "c",
            "template": 'int main(void){ int a=1,b=2; if (_____) printf("%d", _____); return 0; }',
            "answers": {"填空1": "a < b", "第2空": "a"},
            "references": {"填空 1": "a < b", "空2": "b"},
        }, ensure_ascii=False)
        _, bare_fill, bare_detected = extract_photo_fill(f"[图片填空]{bare_payload}\n[文件名: main.c]\n```c\nint main(void){{ int a=1,b=2; if (a < b) printf(\"%d\", b); return 0; }}\n```")
        self.assertTrue(bare_detected)
        self.assertIsNotNone(bare_fill)
        self.assertEqual(bare_fill.numbers, frozenset({1, 2}))
        self.assertEqual(bare_fill.answers, {1: "a < b", 2: "a"})


if __name__ == "__main__":
    unittest.main()
