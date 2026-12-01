"""Check retrieval, prompt injection and the public audit fields without a live model."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.api.routes.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.main import app
from app.services.chat import ChatService
from app.services.deepseek import ModelReply
from app.services.task_experience import experience_prompt, load_experiences, retrieve_experiences
from test_code_delivery import checklist


class ExperienceTests(unittest.TestCase):
    def test_rank_limit_media_fallback_and_empty_query(self):
        self.assertEqual(retrieve_experiences("打印一句欢迎语"), ())
        self.assertEqual(experience_prompt(()), "")
        self.assertEqual(retrieve_experiences("", modes=("image",))[0].id, "EXP-MEDIA-DETAIL")
        self.assertEqual(retrieve_experiences("", modes=("video",))[0].id, "EXP-MEDIA-DETAIL")
        self.assertEqual(retrieve_experiences("", modes=("authorized_file",))[0].id, "EXP-FILE-SHAPE")
        self.assertNotIn("EXP-ANCHOR", {hit.id for hit in retrieve_experiences("阈值改为8")})
        hits = retrieve_experiences("把输出方式改为 TXT", editing=True, context="按组归组，跨行累计去重", limit=1)
        self.assertEqual([hit.id for hit in hits], ["EXP-ANCHOR"])
        self.assertIn("以当前题面和最新用户更正为准", experience_prompt(hits))
        self.assertLessEqual(len(retrieve_experiences(
            "跨行累计 四舍五入 授权文件 无输出", limit=99)), 3)

    def test_decimal_synonyms_and_stdin_header_do_not_recall_file_rules(self):
        initial = retrieve_experiences("恰好半个分也进一分")
        self.assertEqual([hit.id for hit in initial], ["EXP-ROUNDING"])
        revised = retrieve_experiences("把阈值改成未进位金额 0.015 元", editing=True,
                                       context="标准输入，每行两列，无表头")
        self.assertEqual({hit.id for hit in revised}, {"EXP-ANCHOR", "EXP-ROUNDING"})
        self.assertEqual(retrieve_experiences("报错无输出")[0].id, "EXP-RUN-DIAGNOSIS")
        self.assertIn("不声称已有输出", experience_prompt(retrieve_experiences("报错无输出")))

    def test_curated_history_entry_can_be_added_to_catalog(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "experience.json"
            entry = dict(id="EXP-TEST-ARCHIVED", category="归档样本", keywords=["ＣＳＶ 边界"],
                         pitfall="表头形状错误", reminder="独立核对表头", sources=["R1-T09"])
            path.write_text(json.dumps([{}, entry, entry], ensure_ascii=False), encoding="utf-8")
            with self.assertLogs("app.services.task_experience", level="WARNING"):
                catalog = load_experiences(path)
            hits = retrieve_experiences("看一下 csv  边界", catalog=catalog)
            self.assertEqual([hit.id for hit in hits], [entry["id"]])

    def test_grouping_and_file_edit_inject_and_persist_hits_without_extra_calls(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            settings = Settings(_env_file=None, chat_database_path=root / "chat.sqlite3",
                                local_source_workspace=root / "workspace")
            client = Mock()
            service = ChatService(settings, client)
            fence = chr(96) * 3

            def reply(rules, code, cases, file=False):
                marker = "[需要数据文件]\n[逐行验收]\n" if file else ""
                return ModelReply(model="fixture", answer=(
                    rules + marker + f"[文件名: main.py]\n{fence}python\n{code}\n{fence}\n"
                    f"{fence}visionsoul-cases\n{json.dumps(cases, ensure_ascii=False)}\n{fence}"))

            group_code = ("import sys\ncounts = {}\n"
                          "for row in sys.stdin:\n    key, value = row.split('|')\n"
                          "    counts[key] = counts.get(key, 0) + int(value)\n"
                          "for key in sorted(counts):\n    print(key, counts[key])")
            file_code = ("import os\nwith open(os.getenv('VISIONSOUL_DATA_FILE', 'rows.csv')) as data:\n"
                         "    next(data)\n    total = bad = 0\n"
                         "    for row in data:\n        fields = row.strip().split(',')\n"
                         "        if len(fields) != 2:\n            bad += 1\n"
                         "        else:\n            total += int(fields[1])\n"
                         "    print('BAD', bad)\n    print('TOTAL', total)")
            first = reply(checklist(inputs="标准输入，编号和数量", delimiter="竖线", calculation="同键跨行累计，逐组输出"),
                          group_code, [{"stdin": "A|2\nA|3\n", "expected": "A 5\n"}])
            revised = reply(checklist(inputs="从授权文件读取", delimiter="逗号", edge="缺列计 BAD 并继续",
                                      calculation="全部合法行累计数量，输出总和"),
                            file_code, {
                                "sample_file": {"filename": "rows.csv", "content": "id,count\nA,2\nbad\nA,3\n"},
                                "expected": "BAD 1\nTOTAL 5\n",
                                "row_check": {"delimiter": ",", "field_count": 2, "header": "columns", "bad_row": 2,
                                              "warning": "BAD 1", "after_bad": "TOTAL 5"},
                            }, file=True)
            client.complete.side_effect = [first, revised]
            url = "http://127.0.0.1:8765"
            with (patch.dict(app.dependency_overrides, {get_chat_service: lambda: service, get_settings: lambda: settings}),
                  patch("app.api.routes.chat.is_local_browser", return_value=True),
                  patch("app.services.local_ide.launch_ide"),
                  patch("app.services.local_ide.show_sandbox_result", return_value=False),
                  TestClient(app, base_url=url) as http):
                def send(message, request_id, topic=None):
                    response = http.post("/api/chat/messages", json={
                        "space": "work", "open_in_ide": True, "request_id": request_id * 32,
                        "message": message, "conversation_id": topic,
                    })
                    self.assertEqual(response.status_code, 200, response.text)
                    return response.json()

                begin = "编写 Python 程序，编号和数量以竖线分隔。同一键跨行累计，按组输出。"
                v1 = send(begin, "a")
                self.assertEqual(v1["assistant_message"]["experience_hits"], [
                    {"id": "EXP-GROUP", "category": "跨行聚合/去重"}])
                self.assertIn("同键的两条合法记录", client.complete.call_args.args[0][0]["content"])
                self.assertEqual(v1["local_source"]["python_check"]["status"], "awaiting_input")
                topic = v1["conversation_id"]
                edit = "将输入方式切换为授权文件读取，改用英文逗号分隔。表头 id,count，缺列计 BAD 后继续。"
                edit += "将计算规则改为累计所有合法记录总和，输出 BAD 和 TOTAL。"
                v2 = send(edit, "b", topic)
                hits = v2["assistant_message"]["experience_hits"]
                self.assertEqual({hit["id"] for hit in hits}, {"EXP-FILE-SHAPE", "EXP-ANCHOR"})
                prompt = client.complete.call_args.args[0][0]["content"]
                self.assertIn("按本轮输入来源和实际列结构重建文件样例", prompt)
                self.assertIn("用最新要求覆盖清单中受影响的字段", prompt)
                local = v2["local_source"]
                self.assertEqual(local["python_check"]["status"], "awaiting_file", local)
                proof = http.post("/api/chat/sandbox-runs", json={
                    "run_id": local["sandbox_run_id"], "expected": "BAD 1\nTOTAL 13\n",
                    "approved_file": {"filename": "authorized.csv", "content": "id,count\nA,4\nbad\nA,9\n"},
                    "open_result_window": False,
                }).json()
                self.assertEqual((proof["status"], proof["stdout"]), ("passed", "BAD 1\nTOTAL 13\n"))
                restored = http.get(f"/api/chat/conversations/{topic}?space=work").json()["messages"]
                self.assertEqual(restored[-1]["experience_hits"], hits)
                replay = send(edit, "b", topic)
                self.assertTrue(replay["replayed"])
                self.assertEqual(replay["assistant_message"]["experience_hits"], hits)
                self.assertEqual(client.complete.call_count, 2)

    def test_local_clarification_and_companion_do_not_claim_experience_injection(self):
        with TemporaryDirectory() as folder:
            settings = Settings(_env_file=None, chat_database_path=Path(folder) / "chat.sqlite3")
            client = Mock()
            client.complete.return_value = ModelReply(model="fixture", answer="你好")
            service = ChatService(settings, client)
            clarification = service.send(conversation_id=None, image_id=None, request_id="c" * 32,
                space="work", message="编写 Python 程序，逐行读取三列 id,kind,value。按组累计。")
            self.assertEqual(clarification["assistant_message"]["experience_hits"], [])
            client.complete.assert_not_called()
            dialog = service.send(conversation_id=None, image_id=None, request_id="d" * 32,
                space="companion", message="你知道如何四舍五入吗")
            self.assertEqual(dialog["assistant_message"]["experience_hits"], [])
            self.assertNotIn("历史避坑提醒", client.complete.call_args.args[0][0]["content"])


if __name__ == "__main__":
    unittest.main()
