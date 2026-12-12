"""逐行文件样例兜底、列形校验与长回复截断重试保护回归测试。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.api.routes.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.main import app
from app.services.chat import ChatService
from app.services.deepseek import DeepSeekClient
from app.services.file_row_check import FileRowCheck
from app.services.source_files import TRUNCATED_CODE_MESSAGE
from test_code_delivery import checklist


def _source_reply(header: str, code: str, language: str = "python", cases=None) -> str:
    ext = "py" if language == "python" else "c"
    fence = chr(96) * 3
    reply = f"{header}[文件名: main.{ext}]\n{fence}{language}\n{code.rstrip()}\n{fence}\n"
    if cases is not None:
        reply += f"{fence}visionsoul-cases\n{json.dumps(cases, ensure_ascii=False)}\n{fence}\n"
    return reply


ROUTES_CODE_V1 = """import os

bad = 0
rows = []
with open(os.getenv("VISIONSOUL_DATA_FILE", "routes.csv"), encoding="utf-8") as f:
    next(f)
    for raw in f:
        line = raw.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            bad += 1
            continue
        rows.append((parts[0], int(parts[2]) * 100 - int(parts[1])))
print(f"BAD {bad}")
for route, score in sorted(rows, key=lambda item: (item[1], item[0])):
    print(f"{route} {score}")
"""

ROUTES_CODE_V2 = """import os

bad = 0
rows = []
with open(os.getenv("VISIONSOUL_DATA_FILE", "routes.csv"), encoding="utf-8") as f:
    next(f)
    for raw in f:
        line = raw.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) != 3 or not parts[1].isdigit():
            bad += 1
            continue
        cap_raw = parts[2].strip()
        if cap_raw == "":
            cap = 0
        elif cap_raw.isdigit():
            cap = int(cap_raw)
        else:
            bad += 1
            continue
        rows.append((parts[0], cap * 100 - int(parts[1])))
print(f"BAD {bad}")
for route, score in sorted(rows, key=lambda item: (item[1], item[0])):
    print(f"{route} {score}")
"""


class ChatDeliveryGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="visionsoul-guard-test-")
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(
            _env_file=None,
            deepseek_api_key="test-key-not-valid",
            image_storage_dir=Path(self.temp.name) / "images",
            chat_database_path=Path(self.temp.name) / "chat.sqlite3",
            local_source_workspace=Path(self.temp.name) / "workspace",
        )
        self.service = ChatService(self.settings)
        overrides = patch.dict(
            app.dependency_overrides,
            {get_chat_service: lambda: self.service, get_settings: lambda: self.settings},
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        self.enterContext(patch("app.api.routes.chat.is_local_browser", return_value=True))
        self.enterContext(patch("app.services.local_ide.open_source_editor", return_value=("saved", "测试已保存")))
        self.enterContext(patch("app.services.local_ide.show_sandbox_result", return_value=True))

    def _mock_responses(self, responses: list[dict]):
        calls = []

        def handler(request):
            calls.append(json.loads(request.content))
            item = responses[min(len(calls) - 1, len(responses) - 1)]
            return httpx.Response(200, json=item)

        self.service.client = DeepSeekClient(self.settings, httpx.MockTransport(handler))
        return calls

    def test_file_row_check_accepts_tsv_and_empty_field_with_valid_column_count(self):
        tsv_check = FileRowCheck(
            delimiter="\t", field_count=3, header="columns", bad_row=2,
            warning="BAD 1", after_bad="B 10",
        )
        content = "id\tval\tcap\nA\t10\t\nbroken\nB\t10\t1\n"
        self.assertTrue(tsv_check.valid_row("A\t10\t"))
        self.assertFalse(tsv_check.valid_row("broken"))
        self.assertIsNone(tsv_check.sample_problem(content, "BAD 1\nA 10\nB 10\n"))

    def test_r3_t07_user_file_example_is_adopted_and_reused_without_extra_model_call(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        user_case = {
            "sample_file": {"filename": "routes.csv", "content": "route,distance,capacity\nA,12,12\nbroken\nB,10,10\n"},
            "stdin": "",
            "expected": "BAD 1\nB 990\nA 1188\n",
            "row_check": {
                "delimiter": ",", "field_count": 3, "header": "columns",
                "bad_row": 2, "warning": "BAD 1", "after_bad": "B 990",
            },
        }
        header = "[题意核对] " + json.dumps({
            "输入来源与字段": "授权读取 routes.csv，三列 route,distance,capacity",
            "字段分隔符": "逗号",
            "输入样例结构": "题干：每行 3 列、含表头 route,distance,capacity",
            "异常与边界规则": "坏行累计 BAD 并继续",
            "计算与统计口径": "按得分升序、同分按 route 升序",
            "输出格式要求": "屏幕输出 BAD n 及各行 route 得分",
        }, ensure_ascii=False) + "\n"
        # 模型首轮省略 visionsoul-cases，次轮给出错误列形块；均应自动采纳用户已核对样例且不额外调模型。
        bad_block = {"sample_file": {"filename": "routes.csv", "content": "route,distance,capacity\nbad1\nbad2\n"},
                     "stdin": "", "expected": "BAD 2\n",
                     "row_check": {"delimiter": ",", "field_count": 3, "header": "columns", "bad_row": 2,
                                   "warning": "BAD 2", "after_bad": "B 990"}}
        calls = self._mock_responses([
            {"model": "test", "choices": [{"finish_reason": "stop", "message": {
                "content": "[需要数据文件]\n[逐行验收]\n" + _source_reply(header, ROUTES_CODE_V1)}}]},
            {"model": "test", "choices": [{"finish_reason": "stop", "message": {
                "content": "[需要数据文件]\n[逐行验收]\n" + _source_reply(header, ROUTES_CODE_V2, cases=bad_block)}}]},
        ])
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            turn1 = client.post("/api/chat/messages", json={
                "message": (
                    "编写 Python 程序从授权文件 routes.csv 读取逗号分隔三列，坏行累计后继续。"
                    "将下列对象按约定放入 visionsoul-cases：" + json.dumps(user_case, ensure_ascii=False)
                ),
                "request_id": "a" * 32, "space": "work", "open_in_ide": True,
            })
            self.assertEqual(turn1.status_code, 200, turn1.text)
            data1 = turn1.json()
            self.assertEqual(len(calls), 1)
            self.assertEqual(data1["local_source"]["python_check"]["status"], "awaiting_file")

            turn2 = client.post("/api/chat/messages", json={
                "conversation_id": data1["conversation_id"],
                "message": "只更正缺失规则：已有三个字段且 capacity 第三列为空时默认为0，原文件自测样例仍有效。请交付更新后的完整 Python 源码。",
                "request_id": "b" * 32, "space": "work", "open_in_ide": True,
            })
            self.assertEqual(turn2.status_code, 200, turn2.text)
            data2 = turn2.json()
            self.assertEqual(len(calls), 2)
            self.assertEqual(data2["local_source"]["python_check"]["status"], "awaiting_file")

    def test_r2_t06_missing_source_without_truncation_triggers_one_concise_retry(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        complete = _source_reply(
            checklist(),
            "print(int(input()) * 2)\n",
            cases=[{"name": "正常", "stdin": "3\n", "expected": "6\n"}],
        )
        calls = self._mock_responses([
            {"model": "test", "choices": [{"finish_reason": "stop", "message": {
                "content": "接下来我将提供完整源码，计算输入数字的两倍。"}}]},
            {"model": "test", "choices": [{"finish_reason": "stop", "message": {"content": complete}}]},
        ])
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            response = client.post("/api/chat/messages", json={
                "message": "编写 Python 完整源码，读取一个整数并输出两倍。",
                "request_id": "c" * 32, "space": "work", "open_in_ide": True,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(calls), 2)
        check = response.json()["local_source"]["python_check"]
        self.assertEqual(check["status"], "awaiting_input")
        self.assertEqual(check["case_results"][0]["status"], "passed")
        self.assertEqual(check["case_results"][0]["stdout"], "6\n")

    def test_r3_t04_truncated_metadata_retry_preserves_valid_first_source(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        first_valid = _source_reply(checklist(), "print(int(input()) + 1)\n")
        calls = self._mock_responses([
            {"model": "test", "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300},
             "choices": [{"finish_reason": "stop", "message": {"content": first_valid}}]},
            {"model": "test", "usage": {"prompt_tokens": 120, "completion_tokens": 4096, "total_tokens": 4216},
             "choices": [{"finish_reason": "length", "message": {"content": first_valid[:-4]}}]},
        ])
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            response = client.post("/api/chat/messages", json={
                "message": "编写 Python 程序，读取一个整数并输出加一后的结果。",
                "request_id": "d" * 32, "space": "work", "open_in_ide": True,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(calls), 2)
        body = response.json()
        self.assertEqual(body["local_source"]["python_check"]["status"], "awaiting_input")
        self.assertEqual(body["usage"]["total_tokens"], 4516)

    def test_r3_t02_truncated_first_reply_is_still_blocked(self):
        self._mock_responses([
            {"model": "test", "choices": [{"finish_reason": "length", "message": {"content": "int main() {"}}]},
        ])
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            response = client.post("/api/chat/messages", json={
                "message": "编写 C 完整程序处理区间负载。",
                "request_id": "e" * 32, "space": "work", "open_in_ide": True,
            })
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"], TRUNCATED_CODE_MESSAGE)


if __name__ == "__main__":
    unittest.main()
