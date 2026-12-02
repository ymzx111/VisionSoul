from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import Settings, get_settings
from app.main import app
from app.services.code_reruns import source_snapshot
from app.services.deepseek import ModelReply
from app.services.fill_analysis import filled_source, site_blanks, template_blanks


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
        self.assertEqual([by_id[i]["status"] for i in range(1, 6)],
                         ["matches", "suspect", "suspect", "matches", "matches"])
        self.assertIn("落在本空", by_id[2]["analysis"])
        self.assertIn("循环", by_id[3]["hint"])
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
        self.assertEqual(len(desktop["explanation"]), 4)
        self.assertEqual(len(desktop["wrong_explanation"]), 4)
        self.assertIn("预期 5 4 3 2 1｜实际 4 3 2 1 5", desktop["wrong_explanation"][0][1])
        self.assertIn("EXP-POINTER-BOUND", desktop["wrong_explanation"][2][1])
        saved = target.read_text(encoding="utf-8-sig")
        self.assertIn("p + / i", saved)
        self.assertEqual(source_snapshot(desktop["run_id"])[0], saved)
        print("five_blank_summary", json.dumps({
            "elapsed_ms": result["elapsed_ms"],
            "runs": [(run["status"], run["elapsed_ms"]) for run in result["runs"]],
            "diagnostic": result["runs"][0]["diagnostic"].splitlines()[0],
        }, ensure_ascii=False))

    def test_python_without_reference_keeps_coupled_candidates(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "a = ___1___\nb = ___2___\nprint(a + b)\n",
                   "answers": {1: "1", 2: "1"}, "cases": [{"stdin": "", "expected": "4\n"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual([item["status"] for item in result["blanks"]], ["coupled", "coupled"])
        self.assertEqual(len(result["runs"]), 1)
        locations = result["wrong_explanation"][0][1]
        self.assertIn("待核对候选", locations)
        self.assertIn("[1]（第 1 行）", locations)
        self.assertIn("[2]（第 2 行）", locations)
        self.assertIn("预期 4｜实际 2", locations)

    def test_multiline_answer_maps_later_column_and_duplicate_ids_are_rejected(self):
        template = "x=___1___; y=___2___"
        blanks = template_blanks(template)
        source, spans = filled_source(template, blanks, {1: "1\n", 2: "?"})
        self.assertEqual(site_blanks(source, spans, 2, 5), ([2], True))
        with self.assertRaisesRegex(ValueError, "重复"):
            template_blanks("/*[3]*/ ___3___")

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


if __name__ == "__main__":
    unittest.main()
