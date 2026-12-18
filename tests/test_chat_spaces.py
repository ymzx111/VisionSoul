"""用隔离数据库和模拟模型验证空间边界，不使用用户资料或外部 API。"""
from io import BytesIO
from contextlib import closing
import gc
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from fastapi.testclient import TestClient
from app.api.routes.chat import get_chat_service
from app.api.routes.roles import service as get_roles
from app.core.chat_space import WORK_PROMPT
from app.core.config import Settings, get_settings
from app.main import app
from app.services.chat import ChatService
from app.services.chat_store import ChatStore, ChatConflict
from app.services.c_sandbox import run_c_sandbox
from app.services.deepseek import DeepSeekClient, DeepSeekError, ModelReply, TokenUsage
from app.services.images import save_image
from app.services.local_ide import explanation_sections
from app.services.photo_fill import canonical_no_input_checklist, extract_photo_fill, parse_photo_fill, source_tokens
from app.services.role_store import RoleConflict, RoleStore
from app.services.roles import RoleService
from app.services.videos import VideoService
from test_video_chat import make_video, result_payload

EXPLAIN_SOURCE = '''[题意核对]{"输入来源与字段":"标准输入，单个整数","字段分隔符":"换行","输入样例结构":"题干：一行一个整数","异常与边界规则":"无法读取时退出","计算与统计口径":"整数乘以2","输出格式要求":"输出一个整数并换行"}
[文件名: double.c]
```c
#include <stdio.h>
int main(void) {
    int number; // 保存读入的整数
    if (scanf("%d", &number) != 1) return 1; // 输入无效时结束
    printf("%d\\n", number * 2); // 输出两倍结果
    return 0;
}
```
```visionsoul-cases
[{"name":"普通输入","stdin":"4","expected":"8"}]
```
一、题意与整体思路
读取一个整数并输出两倍。用一次乘法即可得到结果。
二、分代码块逐段精讲
块 1｜读取（`scanf("%d", &number)`）
执行：将读到的整数写入 number，读取失败时退出。
用意：`&number` 指明 scanf 要写入的位置。
块 2｜计算与输出（`number * 2`）
执行：先计算两倍，再输出整数和换行。
用意：`%d` 对应整型结果。
三、样例执行过程推演
第 1 步：输入 4 后，number 变为 4。
第 2 步：number * 2 得到 8，程序输出 8。
四、初学者易错点拆解
漏写 `&` 会让 scanf 拿不到正确的存储地址，程序可能崩溃。
'''
PHOTO_FILL_TEMPLATE = '''#include <stdio.h>
int main(void) {
    int number;
    if (scanf("%d", /*[1]*/) != 1) return 1;
    printf("%d\\n", /*[2]*/);
    return 0;
}
'''


COUNTER_TEMPLATE = r'''#include <stdio.h>
int main(void) {
    char s[64];
    int upper = 0, lower = 0, i = 0;
    if (scanf("%63s", s) != 1) return 1;
    while (/*[1]*/) {
        if (s[i] >= 'A' && s[i] <= 'Z') /*[2]*/
        if (s[i] >= 'a' && s[i] <= 'z') /*[3]*/
        /*[4]*/
    }
    printf("upper=%d\n", upper);
    printf("lower=%d\n", /*[5]*/);
    return 0;
}'''
COUNTER_ANSWERS = {"1": r"s[i] != '\0'", "2": "upper++;", "3": "lower++;", "4": "i++;", "5": "upper"}


def counter_screens():
    pages = ["Count uppercase and lowercase letters in one ASCII word (1-63 chars).\n"
             "Example: Ab1!  ->  upper=1, lower=1\n\n" + COUNTER_TEMPLATE,
             "Student answers\n\n" + "\n".join(f"[{k}]  {v}" for k, v in COUNTER_ANSWERS.items())]
    for page in pages:
        screen = Image.new("RGB", (1100, 720), "#172238")
        ImageDraw.Draw(screen).multiline_text((36, 34), page, font=ImageFont.load_default(size=26),
                                              fill="white", spacing=8)
        buffer = BytesIO()
        screen.save(buffer, "PNG")
        yield buffer.getvalue()


class ChatSpaceTests(unittest.TestCase):
    def test_local_discriminators_require_consistent_examples(self):
        from app.services.photo_cases import enrich_photo_cases
        from app.services.python_sandbox import CaseSpec, MAX_CASES, PythonTest

        for inputs, rule, stdin, expected, added in [
            ("两个整数", "输出较大值", "-2 7\n", "7", "7 -2\n"),
            ("数组长度n与n个整数", "指针遍历数组求和", "3\n1 -2 5", "4", "3\n5 -2 1"),
            ("字符串", "统计大小写字母个数", "Ab", "lower:1 upper:1", "AB"),
            ("字符串", "统计大小写字母个数", "Ab", "1 1", None),
            ("字符串", "统计大小写字母个数", "Ab", "upper=2 lower=2", None),
            ("字符串", "统计大小写字母个数", "Abb", "upper=1 lower=2", None),
            ("两个整数", "输出较小值", "4 9", "9", None),
            ("升序数组n个整数", "数组求和", "2 4 5", "9", None),
        ]:
            with self.subTest(inputs=inputs, expected=expected):
                anchor = {"计算与统计口径": rule, "输入来源与字段": inputs}
                seed = CaseSpec(stdin=stdin, expected=expected)
                test = PythonTest(cases=[seed])
                result = enrich_photo_cases(test, anchor)
                self.assertEqual(test.cases, [seed])
                if added:
                    self.assertEqual(result.cases[1].stdin, added)
                    self.assertEqual(result.cases[1].expected, "lower:0 upper:2" if added == "AB" else expected)
                    self.assertIs(enrich_photo_cases(result, anchor), result)
                    full = PythonTest(cases=[seed] * MAX_CASES)
                    self.assertIs(enrich_photo_cases(full, anchor), full)
                else:
                    self.assertIs(result, test)

    def test_review_targets_actual_history_numbers_and_preserves_labels(self):
        from app.services.chat import review_parts
        numbers = {"first": 1, "older": 4, "latest": 6}
        parts = [{"type": "text", "text": "图1（原始题干图）"}] + [
            {"type": "image_url", "image_url": {"detail": "low"}} for _ in numbers]
        for focus, targets in [("图1右栏 图4上方", ["first", "older"]), ("[1] 图99", ["latest"])]:
            with patch("app.services.chat.image_part") as image:
                reviewed = review_parts(parts, list(numbers), numbers, self.settings, focus)
                self.assertEqual([call.args[0] for call in image.call_args_list], targets)
                self.assertIs(reviewed[0], parts[0])
                self.assertTrue(all(call.kwargs["high_detail"] for call in image.call_args_list))

    def test_counter_two_screens_targeted_review_and_wasi(self):
        refs = {**COUNTER_ANSWERS, "5": "lower"}
        code = COUNTER_TEMPLATE
        for k, v in refs.items():
            code = code.replace(f"/*[{k}]*/", v)
        reply = (EXPLAIN_SOURCE.split("[文件名")[0].replace("单个整数", "字符串").replace("一行一个整数", "一行字符串")
                 .replace("整数乘以2", "统计大小写字母个数").replace("一个整数并换行", "大写和小写数量各一行")
                 + "[文件名: count.c]\n```c\n" + code.replace("char s", "// 保存输入\n    char s")
                 + '\n```\n```visionsoul-cases\n[{"name":"对称","stdin":"Ab1!","expected":"upper=1\\nlower=1"}]\n```\n'
                 + """一、题意与整体思路
逐字符统计大小写字母，分别输出两个计数。
二、分代码块逐段精讲
块 1｜读取（`scanf`）
执行：读入一个字符串。
用意：限制长度以避免越界。
块 2｜统计（`i++`）
执行：按字母范围递增对应计数。
用意：移动到下一个字符，遇到结束符退出。
三、样例执行过程推演
第 1 步：读到 A，upper 增至 1。
第 2 步：读到 b，lower 增至 1。
四、初学者易错点拆解
输出小写数量要用 lower，写成 upper 会重复大写数量。
""")
        data = dict(language="c", template=COUNTER_TEMPLATE, answers=COUNTER_ANSWERS, references=refs)
        request = self.photo_request({**data, "uncertain": [5], "anchors": {"5": {"region": "图2下方"}}}, reply)
        request["image_ids"] = [save_image(page, self.settings).image_id for page in counter_screens()]
        self.answers.append("[图片填空]" + json.dumps(data) + "\n" + reply)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text[:400])
            view = response.json()["local_source"]["fill_review_view"]
            self.assertTrue(api.post("/api/chat/messages", json=request).json()["replayed"])
        self.assertEqual(len(self.calls), 2)
        for call, details in zip(self.calls, (["high", "high"], ["high", "high"])):
            parts = call["messages"][-1]["content"]
            self.assertEqual([p["image_url"]["detail"] for p in parts if p["type"] == "image_url"], details)
            self.assertEqual([p["text"] for p in parts if p.get("text", "").startswith("图")], ["图1", "图2"])
        runs = view["evidence"]["runs"]
        self.assertEqual([r["status"] for r in runs], ["mismatch", "passed", "passed"])
        self.assertEqual(runs[0]["cases"][1]["actual"].strip(), "upper=2\nlower=2")
        self.assertEqual(runs[-1]["cases"][1]["actual"].strip(), "upper=2\nlower=0")
        self.assertEqual([card["id"] for card in view["cards"]], [5])

    def test_three_problem_types_deliver_four_desktop_tabs_and_manual_rerun(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("Wasm compiler is optional")
        import tkinter as tk
        from tkinter import ttk
        from types import SimpleNamespace
        from app.services import python_result_window as window
        for index, kind in enumerate(("wrong", "blank", "complete"), 1):
            with self.subTest(kind=kind):
                if kind == "complete":
                    self.answers.append(EXPLAIN_SOURCE)
                    request = {"space": "explain", "message": "读取一个整数，输出它的两倍。"}
                else:
                    request = self.photo_request({"language": "c", "template": PHOTO_FILL_TEMPLATE,
                                                  "answers": {"1": "&number", "2": "number"} if kind == "wrong" else {},
                                                  "references": {"1": "&number", "2": "number * 2"}, "uncertain": []})
                request["request_id"] = f"{index:032x}"
                with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
                      patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
                      patch("app.services.local_ide.show_sandbox_result", return_value=True) as viewer):
                    response = api.post("/api/chat/messages", json=request)
                    self.assertEqual(response.status_code, 200, response.text)
                    source = response.json()["local_source"]
                    self.assertEqual(source["python_check"]["status"], "passed")
                    before = len(self.calls)
                    manual = api.post("/api/chat/sandbox-runs", json={"run_id": source["sandbox_run_id"],
                                      "stdin": "7", "expected": "14", "open_result_window": False})
                    self.assertEqual(manual.status_code, 200, manual.text)
                    self.assertEqual(manual.json()["status"], "passed")
                    self.assertEqual(len(self.calls), before)
                check = viewer.call_args.args[1]
                extra = viewer.call_args.kwargs
                payload = {**check.model_dump(), "name": "acceptance.c", "language": "C", "editor_path": source["path"],
                           "origin": "http://127.0.0.1:8765", "run_id": source["sandbox_run_id"],
                           "explanation": extra.get("explanation"), "wrong_explanation": extra.get("wrong_explanation")}
                review = extra.get("wrong_explanation")
                if getattr(review, "view", None):
                    payload["review_view"] = review.view
                root = tk.Tk()
                root.withdraw()
                try:
                    with (patch.object(window.tk, "Tk", return_value=root), patch.object(window, "arrange"),
                          patch.object(window, "sys", SimpleNamespace(stdin=SimpleNamespace(buffer=BytesIO(json.dumps(payload).encode())), stdout=None)),
                          patch.object(root, "mainloop")):
                        window.main()
                    tabs = next(child for child in root.winfo_children() if isinstance(child, ttk.Notebook))
                    self.assertEqual([tabs.tab(tab, "text") for tab in tabs.tabs()],
                                     ["AI 自测", "手动试跑", "整题讲解", "错题讲解", "样例推演"])
                    for tab in tabs.tabs():
                        tabs.select(tab)
                        root.update_idletasks()
                        self.assertEqual(tabs.select(), tab)
                    if kind == "blank":
                        self.assertEqual(review[0][0], "待提供作答")
                    elif kind == "complete":
                        self.assertFalse(review)
                finally:
                    root.destroy()
                    # Release Tk callback cycles on their owning thread before the next API worker starts.
                    gc.collect()
        self.assertEqual(len(self.calls), 3)

    def test_photo_skeleton_rejects_inserted_initialization_and_anchor_drift(self):
        payload = {"language": "c", "template": "int main(void) {\n int count = /*[1]*/;\n return count;\n}",
                   "answers": {"1": "1"}, "uncertain": [], "references": {"1": "0"},
                   "version": 2, "visible_ids": [1], "anchors": {"1": {"line": 2, "text": " int count = /*[1]*/;"}}}
        self.assertIsNone(parse_photo_fill(json.dumps(payload)).problem)
        payload["template"] = payload["template"].replace("= /*[1]*/", "= 0; /*[1]*/")
        drifted = parse_photo_fill(json.dumps(payload))
        self.assertIn(1, drifted.uncertain)
        self.assertNotIn(1, drifted.answers)
        self.assertIn("赋值及分号", drifted.problem)
        payload.pop("version")
        self.assertIn("赋值及分号", parse_photo_fill(json.dumps(payload)).problem)
        loop = {"language": "c", "template": "int main(void) {\n for (int i=0; /*[1]*/; ++i) {}\n}",
                "answers": {"1": "i < / 3"}, "references": {"1": "i < 3"}, "uncertain": []}
        self.assertIsNone(parse_photo_fill(json.dumps(loop)).problem)
        self.assertEqual(source_tokens('printf("a b\\n"); // comment', "c"), source_tokens('printf( "a b\\n" );', "c"))
        self.assertNotEqual(source_tokens('printf("a b");', "c"), source_tokens('printf("ab");', "c"))

    def test_photo_reference_solution_checks_skeleton_before_original_run(self):
        payload = {"language": "c", "template": PHOTO_FILL_TEMPLATE.replace("int number;", "int number = 0;"),
                   "answers": {"1": "&number", "2": "number"}, "uncertain": [],
                   "references": {"1": "&number", "2": "number * 2"}}
        reply = "[图片填空]" + json.dumps(payload) + "\n" + EXPLAIN_SOURCE
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIn("骨架语句不一致", fill.problem)

    def test_anchor_uncertainty_stays_local_and_keeps_nonsequential_ids(self):
        payload = {"version": 2, "language": "python", "template": "a = ___8___\nb = ___2___\nprint(a+b)\n",
                   "visible_ids": [2, 8], "answers": {"8": "1", "2": "2"}, "references": {"8": "1", "2": "2"},
                   "uncertain": [], "anchors": {"8": {"line": 1, "text": "a = ___8___"},
                                                  "2": {"line": 2, "text": "b = ?", "region": "右栏手写区"}}}
        fill = parse_photo_fill(json.dumps(payload))
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.answers, {8: "1"})
        self.assertEqual(fill.uncertain, {2})
        self.assertIn("右栏手写区", fill.notice)
        self.assertNotIn("[8]", fill.notice)
        payload["anchors"]["8"]["line"] = 99
        payload["anchors"]["8"]["text"] = "  a = ___8___"
        fill = parse_photo_fill(json.dumps(payload))
        self.assertEqual(fill.answers, {8: "1"})
        self.assertEqual(fill.uncertain, {2})

    def test_faint_suffixes_use_only_free_space(self):
        from app.services.images import code_image_bytes
        from PIL import ImageDraw
        source = Image.new("RGB", (240, 100), "white")
        draw = ImageDraw.Draw(source)
        for y in (20, 60):
            draw.rectangle((5, y, 80, y+8), fill="black")
            draw.rectangle((110, y, 134, y+7), outline="#aaaaaa")
        buf = BytesIO()
        source.save(buf, format="PNG")
        result = Image.open(BytesIO(code_image_bytes(buf.getvalue(), labels_only=True)))
        self.assertEqual(source.crop((0,0,100,100)).tobytes(), result.crop((0,0,100,100)).tobytes())
        self.assertLess(result.crop((135,0,240,100)).convert("L").getextrema()[0], 100)

    def test_faint_suffixes_never_invade_adjacent_code_rows(self):
        from app.services.images import code_image_bytes
        from PIL import ImageDraw
        source = Image.new("RGB", (320, 120), "white")
        draw = ImageDraw.Draw(source)
        # 相邻行距仅 18px，行高 10px，验证增强后行尾标记不跨入中间空白行与相邻行
        for y in (20, 38, 56):
            draw.rectangle((10, y, 100, y + 10), fill="black")
        for y in (20, 56):
            draw.rectangle((150, y, 210, y + 10), outline="#aaaaaa")
        buf = BytesIO()
        source.save(buf, format="PNG")
        result = Image.open(BytesIO(code_image_bytes(buf.getvalue(), labels_only=True))).convert("L")
        # 中间行 (y=38..48) 右侧区域必须保持纯白，不能被上下两行的增强标记侵入
        self.assertEqual(result.crop((145, 38, 260, 48)).getextrema()[0], 255)

    def test_explanation_images_keep_configured_detail_and_only_enhance_high_review(self):
        from app.services.deepseek import image_part
        from app.services.images import find_image
        buffer = BytesIO()
        Image.new("RGBA", (300, 120), (255, 255, 255, 0)).save(buffer, "PNG")
        image_id = save_image(buffer.getvalue(), self.settings).image_id
        path, _ = find_image(image_id, self.settings)
        original = path.read_bytes()
        low = image_part(image_id, self.settings, code_reading=True)
        self.assertEqual(low["image_url"]["detail"], "low")
        part = image_part(image_id, self.settings, code_reading=True, high_detail=True)
        self.assertEqual(part["image_url"]["detail"], "high")
        import base64
        view = Image.open(BytesIO(base64.b64decode(part["image_url"]["url"].split(",", 1)[1])))
        self.assertEqual(view.size, (600, 240))
        self.assertEqual(view.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(image_part(image_id, self.settings)["image_url"]["detail"], self.settings.deepseek_image_detail)

    def test_copied_student_code_uses_references_without_rewriting_original(self):
        data = dict(language="c", template=PHOTO_FILL_TEMPLATE.replace("int number;", "int number; // 输入整数"),
                    answers={"1":"&number","2":"number"}, references={"1":"&number","2":"number * 2"})
        request = self.photo_request(data, EXPLAIN_SOURCE.replace("number * 2);", "number);"))
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text[:200])
            source = response.json()["local_source"]
            runs = source["fill_review_view"]["evidence"]["runs"]
            self.assertEqual(runs[0]["cases"][0]["actual"].strip(), "4")
            self.assertEqual(runs[-1]["cases"][0]["actual"].strip(), "8")
            self.assertEqual(source["python_check"]["status"], "passed")
            self.assertIn("number * 2", Path(source["path"]).read_text(encoding="utf-8-sig"))
        self.assertEqual(len(self.calls), 1)

    def test_nested_end_label_and_checklist_colon_need_no_retry(self):
        template = PHOTO_FILL_TEMPLATE.replace("/*[2]*/);", "number); // /*[2]*/")
        request = self.photo_request(dict(language="c", template=template,
                                          answers={"1": "&number", "2": "number"},
                                          references={"1": "&number", "2": "number * 2"}),
                                     EXPLAIN_SOURCE.replace("[题意核对]", "[题意核对]："))
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text[:200])
            source = response.json()["local_source"]
            self.assertEqual(source["python_check"]["status"], "passed")
            runs = source["fill_review_view"]["evidence"]["runs"]
            self.assertEqual(runs[0]["cases"][0]["actual"].strip(), "4")
            self.assertEqual(runs[-1]["cases"][0]["actual"].strip(), "8")
            self.assertTrue(api.post("/api/chat/messages", json=request).json()["replayed"])
        self.assertEqual(len(self.calls), 1)

    def test_uncertain_photo_recovers_once_and_keeps_real_sandbox_and_replay(self):
        data = {"language": "c", "template": PHOTO_FILL_TEMPLATE, "answers": {"1": "&number"},
                "uncertain": [2], "references": {"1": "&number", "2": "number * 2"}}
        request = self.photo_request(data)
        self.answers.append("[图片填空]" + json.dumps({**data, "answers": {"1": "&number", "2": "number"},
                                                     "uncertain": []}) + "\n" + EXPLAIN_SOURCE)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            source = response.json()["local_source"]
            self.assertEqual(source["python_check"]["status"], "passed")
            self.assertEqual(source["fill_review_view"]["evidence"]["runs"][0]["cases"][0]["actual"].strip(), "4")
            replay = api.post("/api/chat/messages", json=request).json()
            self.assertTrue(replay["replayed"])
        self.assertEqual(len(self.calls), 2)
        for call, detail in zip(self.calls, ("high", "high")):
            images = [part for part in call["messages"][-1]["content"] if part["type"] == "image_url"]
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["image_url"]["detail"], detail)
        self.assertIn("唯一一次按需高清复核", self.calls[1]["messages"][0]["content"])

    def test_clear_photo_uses_one_high_request_and_format_repair_keeps_detail(self):
        buffer = BytesIO()
        Image.new("RGB", (24, 24), "white").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        self.answers.extend([EXPLAIN_SOURCE, "先把这个数乘以 2。", EXPLAIN_SOURCE])
        self.send(space="explain", image_id=image)
        self.assertEqual(len(self.calls), 1)
        self.send(space="explain", image_id=image)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual([call["messages"][-1]["content"][-1]["image_url"]["detail"] for call in self.calls],
                         ["high", "high", "high"])

    def test_marked_code_misclassified_as_inapplicable_gets_one_high_review(self):
        request = self.photo_request(dict(language="c", template=PHOTO_FILL_TEMPLATE,
            answers={"1":"&number","2":"number"}, references={"1":"&number","2":"number * 2"}))
        self.answers.insert(0, "[讲解不适用]\n图片是一道 C 语言代码填空/纠错题，右侧有浅色行尾注释标号。")
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["local_source"]["python_check"]["status"], "passed")
        self.assertEqual([c["messages"][-1]["content"][-1]["image_url"]["detail"]
                          for c in self.calls], ["high", "high"])

    def test_photo_slot_review_is_bounded_and_skips_unrelated_images(self):
        buffer = BytesIO()
        Image.new("RGB", (24, 24), "white").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        self.answers.extend(["[讲解不适用]\n这是一张风景照。", "int i; // 填空①",
                             "[讲解不适用]\n可见代码填空标号。"])
        self.send(space="explain", image_id=image)
        self.assertEqual(len(self.calls), 1)
        result = self.send(space="explain", image_id=image)
        self.assertIn("[需确认题意]", result["assistant_message"]["content"])
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[-1]["messages"][-1]["content"][-1]["image_url"]["detail"], "high")

    def test_incomplete_photo_reuses_high_detail_delivery_retry(self):
        buffer = BytesIO()
        Image.new("RGB", (24, 24), "white").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        self.answers.extend(["```c\nint main(", EXPLAIN_SOURCE])
        self.send(space="explain", image_id=image)
        self.assertEqual([call["messages"][-1]["content"][-1]["image_url"]["detail"]
                          for call in self.calls], ["high", "high"])

    def test_shifted_uncertain_review_keeps_complete_first_delivery(self):
        payload = dict(language="c", template=PHOTO_FILL_TEMPLATE,
                       answers={"1":"&number","2":"number"}, uncertain=[],
                       references={"1":"&number","2":"number * 2"})
        request = self.photo_request(payload)
        # Exercise the selective low-to-high fallback with three attachments.
        request["image_ids"].extend(save_image(page, self.settings).image_id for page in counter_screens())
        shifted = dict(payload, template=PHOTO_FILL_TEMPLATE.replace("[1]", "[6]").replace("[2]", "[7]"),
                       answers={}, uncertain=[6,7], references={"6":"&number","7":"number * 2"})
        self.answers.append("[图片填空]" + json.dumps(shifted) + "\n" + EXPLAIN_SOURCE)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.chat.visual_review_request", return_value=(True, "")),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
        self.assertEqual(len(self.calls), 2)
        view = response.json()["local_source"]["fill_review_view"]
        self.assertEqual([row["id"] for row in view["evidence"]["blanks"]], [1,2])

    def test_incomplete_review_does_not_discard_complete_photo_source(self):
        request = self.photo_request(dict(language="c", template=PHOTO_FILL_TEMPLATE,
            answers={"1":"&number"}, uncertain=[2], references={"1":"&number","2":"number * 2"}))
        self.answers.append("只能看清第一空。")
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["local_source"]["python_check"]["status"], "passed")
        self.assertEqual(len(self.calls), 2)

    def test_complete_photo_visual_blocker_reviews_but_semantic_question_does_not(self):
        buffer = BytesIO()
        Image.new("RGB", (24, 24), "white").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        self.answers.extend(["[需确认题意]\n[需看清画面]\n右下角题面输入上限看不清。", EXPLAIN_SOURCE,
                             "[需确认题意]\n两条清晰规则相互冲突，应该大于还是大于等于？"])
        result = self.send(space="explain", image_id=image)
        self.assertIn("[文件名:", result["assistant_message"]["content"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0]["messages"][-1]["content"][-1]["image_url"]["detail"], "high")
        self.assertEqual(self.calls[1]["messages"][-1]["content"][-1]["image_url"]["detail"], "high")
        self.send(space="explain", image_id=image)
        self.assertEqual(len(self.calls), 3)

    def test_configured_high_photo_does_not_repeat_visual_review(self):
        self.settings.deepseek_image_detail = "high"
        request = self.photo_request({"language": "c", "template": PHOTO_FILL_TEMPLATE, "answers": {},
                                      "uncertain": [2], "references": {"1": "&number", "2": "number * 2"}})
        result = self.send(space="explain", image_ids=request["image_ids"])
        self.assertIn("[2]", result["assistant_message"]["content"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["messages"][-1]["content"][-1]["image_url"]["detail"], "high")

    def test_high_review_failure_preserves_first_result_without_another_call(self):
        request = self.photo_request({"language": "c", "template": PHOTO_FILL_TEMPLATE, "answers": {"1": "&number"},
                                      "uncertain": [2], "references": {"1": "&number", "2": "number * 2"}})
        with patch.object(self.client, "complete", side_effect=[ModelReply(
                answer=self.answers[0], model="deepseek-flash"), DeepSeekError("网络暂时不可用", 503)]) as model:
            result = self.send(space="explain", image_ids=request["image_ids"])
        self.assertEqual(model.call_count, 2)
        self.assertIn("[2]", result["assistant_message"]["content"])
        self.assertIn("完整", model.call_args_list[1].args[0][0]["content"])

    def test_remembered_photo_starts_low_and_review_usage_is_combined(self):
        data = {"language": "c", "template": PHOTO_FILL_TEMPLATE, "answers": {"1": "&number"},
                "uncertain": [2], "references": {"1": "&number", "2": "number * 2"}}
        request = self.photo_request(data)
        image = request["image_ids"][0]
        self.answers[:] = [EXPLAIN_SOURCE]
        first = self.send(space="explain", image_ids=[image])
        partial = "[图片填空]" + json.dumps(data) + "\n" + EXPLAIN_SOURCE
        usage = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        with patch.object(self.client, "complete", side_effect=[ModelReply(answer=partial, model="deepseek-flash", usage=usage),
                ModelReply(answer=EXPLAIN_SOURCE, model="deepseek-flash", usage=usage)]) as model:
            second = self.send(space="explain", conversation=first["conversation_id"], message="继续核对手写作答")
        self.assertEqual(model.call_count, 2)
        self.assertEqual(second["usage"]["total_tokens"], 30)
        for call, detail in zip(model.call_args_list, ("low", "high")):
            images = [part for part in call.args[0][-1]["content"] if part["type"] == "image_url"]
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["image_url"]["detail"], detail)

    def test_no_input_photo_checklist_normalizes_wording_without_touching_stdin(self):
        fields = {"输入来源与字段": "程序内固定数组", "字段分隔符": "空白", "输入样例结构": "固定数组，无需输入",
                  "异常与边界规则": "三个元素", "计算与统计口径": "求和", "输出格式要求": "整数和换行"}
        answer = '[题意核对]' + json.dumps(fields, ensure_ascii=False) + '\n[文件名: sum.c]\n```c\nint main(void){return 0;}\n```'
        from app.services.source_files import validate_task_checklist
        checked = validate_task_checklist(canonical_no_input_checklist(answer))
        self.assertEqual((checked["字段分隔符"], checked["输入样例结构"]), ("无", "不适用"))
        stdin_answer = answer.replace("return 0;", 'int n; scanf("%d", &n); return 0;')
        self.assertEqual(canonical_no_input_checklist(stdin_answer), stdin_answer)

    def test_photo_self_check_reuses_existing_single_delivery_retry(self):
        bad = {"language": "c", "template": PHOTO_FILL_TEMPLATE.replace("int number;", "int number=0;"),
               "answers": {"1": "&number", "2": "number"}, "uncertain": [],
               "references": {"1": "&number", "2": "number * 2"}}
        request = self.photo_request(bad)
        self.answers[0] = self.answers[0].replace(EXPLAIN_SOURCE.splitlines()[0] + "\n", "", 1)
        good = {**bad, "template": PHOTO_FILL_TEMPLATE}
        self.answers.append("[图片填空]" + json.dumps(good) + "\n" + EXPLAIN_SOURCE)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()["local_source"]
        self.assertNotIn("int number=0;", source["fill_review_view"]["evidence"]["source"])
        self.assertEqual(len(self.calls), 2)
        self.assertIn("图片填空自检未通过", self.serialized())
        self.assertIn("源码前须有且仅有一条", self.serialized())

    def test_grounded_photo_uses_actual_four_in_chat_desktop_history_and_replay(self):
        template = ('#include <stdio.h>\nint main(void) {\n int a[5]={-3,0,2,-1,4};\n'
                    ' int count=/*[1]*/;\n for(int i=0;i<5;++i) { if(/*[2]*/) ++count; }\n'
                    ' printf("%d\\n",count);\n return 0;\n}\n')
        corrected = template.replace("/*[1]*/", "0").replace("/*[2]*/", "a[i]<0")
        corrected = corrected.replace("int count=0;", "int count=0; // 计数从零开始")
        reply = (EXPLAIN_SOURCE.split("[文件名:")[0] + '[原答试跑]\n实际输出为 3，错空是 [8]。\n'
                 + '[文件名: negative.c]\n```c\n' + corrected + '```\n'
                 + '```visionsoul-cases\n[{"name":"题面样例","stdin":"","expected":"2"}]\n```\n'
                 + "一、题意与整体思路" + EXPLAIN_SOURCE.split("一、题意与整体思路")[1])
        why = "count 记录已经发现的负数，循环开始前还没读到任何元素，应该从零计起。"
        request = self.photo_request({"language": "c", "template": template, "answers": {"1": "1", "2": "a[i]<=0"},
                                      "contexts": {"1": why, "2": "实测 a[i] 导致实际输出为 3，测试失败。"},
                                      "uncertain": [], "references": {"1": "0", "2": "a[i]<0"}}, reply)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True) as viewer):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
            content = turn["assistant_message"]["content"]
            self.assertIn("实际 4", content)
            self.assertNotIn("实际输出为 3", content)
            self.assertNotIn("[8]", content)
            self.assertIn("实际 4", "\n".join(viewer.call_args.kwargs["explanation"]))
            saved = api.get(f'/api/chat/conversations/{turn["conversation_id"]}?space=explain').json()
            self.assertEqual(saved["messages"][-1]["content"], content)
            replay = api.post("/api/chat/messages", json=request).json()
            self.assertEqual(replay["assistant_message"]["content"], content)
            cards = replay["local_source"]["fill_review_view"]["cards"]
            evidence = replay["local_source"]["fill_review_view"]["evidence"]
            self.assertEqual([r["status"] for r in evidence["runs"]],
                             ["mismatch", "passed", "mismatch", "mismatch", "passed"])
            self.assertEqual([r["cases"][0]["actual"].strip() for r in evidence["runs"]], ["4", "2", "3", "3", "2"])
            self.assertEqual([c["classification"] for c in cards], ["located", "located"])
            self.assertEqual(cards[0].get("ai_context"), why)
            self.assertNotIn("ai_context", cards[1])
            self.assertIsNotNone(api.get("/api/chat/review-preview").json())
            self.assertEqual(len(self.calls), 1)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="visionsoul-space-test-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = Settings(_env_file=None, mistake_profile="test", deepseek_api_key="test-only-invalid",
            chat_database_path=root / "chat.sqlite3", role_database_path=root / "roles.sqlite3",
            image_storage_dir=root / "images", video_storage_dir=root / "videos", audio_enabled=False,
            local_source_workspace=root / "workspace")
        self.calls = []
        self.answers = []
        def handler(request):
            body = json.loads(request.content)
            self.calls.append(body)
            answer = (self.answers.pop(0) if self.answers else
                      json.dumps(result_payload(), ensure_ascii=False) if body.get("response_format") else "测试回答")
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [
                {"message": {"content": answer}, "finish_reason": "stop"}]})
        self.client = DeepSeekClient(self.settings, httpx.MockTransport(handler))
        self.chat = ChatService(self.settings, self.client)
        self.roles = RoleService(self.settings, self.client)
        self.counter = 0

    def send(self, space="work", message="请分析", conversation=None, request=None, **kwargs):
        self.counter += 1
        return self.chat.send(space=space, conversation_id=conversation, request_id=request or f"{self.counter:032x}",
                              message=message, image_id=kwargs.pop("image_id", None), **kwargs)

    def serialized(self):
        return json.dumps(self.calls[-1]["messages"], ensure_ascii=False)

    def api(self, application=app, **options):
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_chat_service] = lambda: self.chat
        app.dependency_overrides[get_roles] = lambda: self.roles
        self.addCleanup(app.dependency_overrides.clear)
        return TestClient(application, **options)

    def test_work_never_reads_role_store_and_keeps_own_image_context(self):
        before = self.settings.roles_path.read_bytes()
        buffer = BytesIO()
        Image.new("RGB", (20, 20), "green").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        with patch("app.services.chat.RoleStore", side_effect=AssertionError("work read role")), \
             patch("app.services.videos.load_persona", side_effect=AssertionError("work read persona")):
            first = self.send(message="工作专用上下文", image_id=image)
            self.send(message="继续解释", conversation=first["conversation_id"])
        self.assertIn("工作专用上下文", self.serialized())
        self.assertTrue(self.calls[-1]["messages"][0]["content"].startswith(WORK_PROMPT + "\n"))
        self.assertNotIn("小灵", self.serialized())
        self.assertEqual(self.settings.roles_path.read_bytes(), before)
        self.assertEqual(first["space"], "work")
        self.assertEqual(first["persona_id"], "work-v1")

    def test_work_history_lists_latest_fifteen_without_deleting_older_topics(self):
        topics = []
        for day in range(1, 18):
            with patch("app.services.chat_store.now_iso", return_value=f"2026-11-{day:02d}T16:30:00+00:00"):
                topics.append(self.send(message=f"话题 {day}")["conversation_id"])

        with self.api() as api:
            rows = api.get("/api/chat/conversations?kind=all&space=work").json()
            self.assertEqual([row["id"] for row in rows], list(reversed(topics[-15:])))
            self.assertEqual(rows[0]["created_at"], "2026-11-17T16:30:00+00:00")
            self.assertEqual(rows[0]["title"], "话题 17")
            self.assertEqual(api.get(f"/api/chat/conversations/{topics[0]}?space=work").status_code, 200)

    def test_companion_uses_confirmed_memory_work_does_not(self):
        self.roles.store.add_memory("preference", "角色记忆暗号紫色星星")
        self.send("companion")
        self.assertIn("角色记忆暗号紫色星星", self.serialized())
        self.assertIn("活泼俏皮", self.serialized())
        self.send("work")
        self.assertNotIn("角色记忆暗号紫色星星", self.serialized())
        self.assertNotIn("活泼俏皮", self.serialized())

    def test_cross_space_followup_and_replay_rejected_before_model(self):
        first = self.send(request="a" * 32)
        for kwargs in [{"conversation": first["conversation_id"]}, {"request": "a" * 32}]:
            with self.assertRaises(DeepSeekError) as error:
                self.send("companion", **kwargs)
            self.assertEqual(error.exception.status_code, 409)
        replay = self.send(request="a" * 32)
        self.assertTrue(replay["replayed"])
        self.assertEqual(len(self.calls), 1)

    def test_explanation_prompt_and_topic_history_are_scoped_to_explanation(self):
        work = self.send("work", message="编写一个求和程序")
        self.assertNotIn("分代码块逐段精讲", self.serialized())
        self.answers.append(EXPLAIN_SOURCE)
        explain = self.send("explain", message="给定一个整数，求它的两倍。")
        self.assertEqual(explain["persona_id"], "explain-v1")
        self.assertIn("[题意核对]", self.serialized())
        self.assertIn("分代码块逐段精讲", self.serialized())
        self.assertIn("样例执行过程推演", self.serialized())
        self.assertNotIn("编写一个求和程序", self.serialized())
        with self.assertRaises(DeepSeekError) as error:
            self.send("explain", conversation=work["conversation_id"])
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(len(self.calls), 2)
        with self.api() as api:
            self.assertEqual(api.get("/api/chat/status?space=explain").json()["name"], "讲解助手")
            for space, turn in [("work", work), ("explain", explain)]:
                rows = api.get(f"/api/chat/conversations?kind=all&space={space}").json()
                self.assertEqual([row["id"] for row in rows], [turn["conversation_id"]])

    def test_explanation_regenerates_missing_source_runs_wasi_and_delivers_to_desktop(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("Wasm 编译器未安装")
        launcher = Path(self.temp.name) / "devenv.exe"
        launcher.touch()
        self.settings.local_visual_studio = launcher
        self.answers.extend(["先把这个数乘以 2。", EXPLAIN_SOURCE])
        request = {"request_id": "e" * 32, "message": "讲解一道 C 题，从标准输入读一个整数，输出它的两倍。", "space": "explain"}
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.launch_ide") as launch,
              patch("app.services.local_ide.show_sandbox_result", return_value=True) as viewer):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
            source = turn["local_source"]
            check = source["python_check"]
            self.assertEqual(source["status"], "opened")
            self.assertTrue(source["desktop_result_opened"])
            self.assertEqual(check["status"], "passed")
            self.assertEqual(check["case_results"][0]["stdout"].strip(), "8")
            path = Path(source["path"])
            self.assertIn("保存读入的整数", path.read_text(encoding="utf-8-sig"))
            self.assertEqual(viewer.call_args.args[0], path)
            self.assertEqual(viewer.call_args.args[1].case_results[0].stdout.strip(), "8")
            self.assertEqual(viewer.call_args.kwargs["run_id"], source["sandbox_run_id"])
            sections = viewer.call_args.kwargs["explanation"]
            self.assertEqual(len(sections), 4)
            self.assertEqual(sections[0], "读取一个整数并输出两倍。用一次乘法即可得到结果。")
            self.assertIn("块 1｜读取", sections[1])
            self.assertIn("块 2｜计算与输出", sections[1])
            self.assertIn("第 2 步：number * 2 得到 8", sections[2])
            self.assertIn("程序可能崩溃", sections[3])
            self.assertNotIn("visionsoul-cases", "\n".join(sections))
            self.assertIn("上一版讲解交付未通过", self.serialized())
            self.assertEqual(len(self.calls), 2)

            url = f'/api/chat/conversations/{turn["conversation_id"]}?space=explain'
            saved = api.get(url).json()["messages"][-1]["local_source"]
            self.assertEqual(saved["python_check"], check)
            self.assertNotIn("sandbox_run_id", saved)
            replay = api.post("/api/chat/messages", json=request).json()
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["local_source"]["python_check"], check)
            self.assertEqual(len(self.calls), 2)
            launch.assert_called_once()
            viewer.assert_called_once()

    def test_explanation_sections_keep_legacy_replies_readable(self):
        reply = ("[文件名: old.c]\r\n```c\r\n// 三、初学者易错点\r\n```\r\n"
                 "### **① 整体解题思路：** 读取后求和。\r\n"
                 "② 关键代码模块与变量分工：sum 记录总和。\r\n"
                 "③ 初学者易错点：先把 sum 置零。\r\n\r\n时间依据（用户校对白）：\r\n附加依据。")
        self.assertEqual(explanation_sections(reply), ["读取后求和。", "sum 记录总和。", "先把 sum 置零。"])

    def photo_request(self, payload, reply=EXPLAIN_SOURCE):
        if payload["language"] == "c" and not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("Wasm 编译器未安装")
        buffer = BytesIO()
        Image.new("RGB", (24, 24), "white").save(buffer, "PNG")
        image = save_image(buffer.getvalue(), self.settings).image_id
        self.answers.append("[图片填空]" + json.dumps(payload, ensure_ascii=False) + "\n" + reply)
        return {"request_id": "e" * 32, "message": "讲解这道题", "space": "explain", "image_ids": [image]}

    def test_local_photo_mismatch_keeps_original_run(self):
        request = self.photo_request(dict(language="c", uncertain=[],
            template=PHOTO_FILL_TEMPLATE.replace("int number;", "int number = 0;"),
            answers={"1": "&number", "2": "number"}, references={"1": "&number", "2": "number * 2"}))
        self.answers.append(self.answers[-1])
        async def loopback(scope, receive, send):
            await app({**scope, "client": ("127.0.0.1", 45000)}, receive, send)

        with (self.api(loopback, base_url="http://127.0.0.1:18769") as api,
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            response = api.post("/api/chat/messages", json=request, headers={"Origin": "http://127.0.0.1:18769"})
        self.assertEqual(response.status_code, 200, response.text)
        local = response.json()["local_source"]
        evidence = local["fill_review_view"]["evidence"]
        self.assertIn("int number = 0;", evidence["source"])
        self.assertEqual(evidence["runs"][0]["status"], "mismatch")
        self.assertEqual(local["python_check"]["status"], "passed")

    def test_answered_photo_runs_original_before_corrected_and_keeps_compiler_evidence(self):
        request = self.photo_request({"language": "c", "template": PHOTO_FILL_TEMPLATE, "uncertain": [],
                                      "answers": {"1": "&number", "2": "number *"},
                                      "references": {"1": "&number", "2": "number * 2"}})
        runs = []

        def track(settings, code, language, test, **kwargs):
            runs.append((code, test.cases))
            return run_c_sandbox(settings, code, language, test, **kwargs)

        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True) as viewer,
              patch("app.services.fill_analysis.run_c_sandbox", side_effect=track),
              patch("app.api.routes.chat.run_c_sandbox", side_effect=track)):
            response = api.post("/api/chat/messages", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
            self.assertNotIn("[图片填空]", turn["assistant_message"]["content"])
            self.assertIn("[图片填空]", self.serialized())
            self.assertEqual(len(self.calls), 1)
            self.assertIn('printf("%d\\n", number *);', runs[0][0])
            self.assertIn("保存读入的整数", runs[-1][0])
            self.assertTrue(all(cases == runs[-1][1] for _, cases in runs))
            self.assertEqual(turn["local_source"]["python_check"]["status"], "passed")
            self.assertEqual(len(viewer.call_args.kwargs["explanation"]), 4)
            review = turn["local_source"]["fill_review"]
            view = turn["local_source"]["fill_review_view"]
            self.assertEqual([card["id"] for card in view["cards"]], [2])
            self.assertIn("修正版用例通过", view["summary"])
            self.assertEqual(view["evidence"]["runs"][-1]["cases"][0]["actual"].strip(), "8")
            self.assertEqual(len(review), 4)
            self.assertEqual(viewer.call_args.kwargs["wrong_explanation"], [tuple(row) for row in review])
            evidence = review[0][1]
            self.assertIn("原始作答 · 编译阶段", evidence)
            self.assertIn("error:", evidence)
            self.assertIn("修正版（同一组用例）", evidence)
            self.assertIn("实际 8", evidence)
            before_replay = len(runs)
            replay = api.post("/api/chat/messages", json=request).json()
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["local_source"]["fill_review"], review)
            self.assertEqual(replay["local_source"]["fill_review_view"], view)
            self.assertEqual(len(runs), before_replay)
            viewer.assert_called_once()

    def test_blank_and_uncertain_photo_continue_to_corrected_sandbox(self):
        for label, answers, uncertain in (("empty", {}, []), ("uncertain", {"1": "&number", "2": "x"}, [2])):
            with self.subTest(label=label):
                request = self.photo_request({"language": "c", "template": PHOTO_FILL_TEMPLATE, "answers": answers,
                                              "uncertain": uncertain, "references": {"2": "number * 2"}})
                if uncertain:
                    self.answers.append(self.answers[-1])  # Still unclear after the single high-detail review.
                request["request_id"] = "a" * 32 if not uncertain else "b" * 32
                with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
                      patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
                      patch("app.services.local_ide.show_sandbox_result", return_value=True) as viewer,
                      patch("app.services.photo_fill.run_c_sandbox", wraps=run_c_sandbox) as tentative):
                    response = api.post("/api/chat/messages", json=request)
                    self.assertEqual(response.status_code, 200, response.text)
                    turn = response.json()
                    self.assertEqual(turn["local_source"]["python_check"]["status"], "passed")
                    review = viewer.call_args.kwargs["wrong_explanation"]
                    if uncertain:
                        notice = turn["assistant_message"]["content"].splitlines()[0]
                        self.assertIn("[2]", notice)
                        self.assertNotIn("[1]", notice)
                        tentative.assert_called_once()
                        self.assertIn('scanf("%d", &number)', tentative.call_args.args[1])
                        self.assertIn('printf("%d\\n", number * 2)', tentative.call_args.args[1])
                        self.assertIn("原答整体未验证", review[0][1])
                        self.assertIn("暂定试跑", review[1][1])
                    else:
                        tentative.assert_not_called()
                        self.assertEqual(review[0][0], "待提供作答")
        self.assertEqual(len(self.calls), 3)

    def test_recursive_photo_repairs_wrong_expected_before_both_runs(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI 未安装")
        template = "def fact(n):\n    return 1 if n == 0 else n ___1___ fact(n-1)\nprint(fact(int(input())))\n"
        context = "每一层的 n 都要乘以下一层 fact 的返回值，加号会把递归连乘变成累加。"
        head = EXPLAIN_SOURCE.split("[文件名:")[0].replace("单个整数", "非负整数 n").replace("整数乘以2", "递归求n的阶乘")
        reply = (head + "[文件名: fact.py]\n```python\n# 递归求阶乘\n" + template.replace("___1___", "*")
                 + '```\n```visionsoul-cases\n[{"name":"正整数","stdin":"5","expected":"16"}]\n```\n'
                 + "一、题意与整体思路" + EXPLAIN_SOURCE.split("一、题意与整体思路")[1])
        request = self.photo_request({"language":"python", "template":template, "answers":{"1":"+"},
                                      "references":{"1":"*"}, "contexts":{"1":context}}, reply)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            result = api.post("/api/chat/messages", json=request)
            self.assertEqual(result.status_code, 200, result.text[:200])
            view = result.json()["local_source"]["fill_review_view"]
            runs = view["evidence"]["runs"]
            self.assertEqual([runs[0]["status"], runs[-1]["status"]], ["mismatch","passed"])
            self.assertTrue(all(r["cases"][0]["expected"] == "120" for r in runs))
            self.assertEqual(view["cards"][0]["ai_context"], context)
            preview = api.get("/api/chat/review-preview").json()
            library = api.get("/api/chat/mistakes").json()
            self.assertEqual(library["profile"], "test")
            self.assertEqual(len(library["items"]), 1)
            attempt = library["items"][0]["attempts"][0]
            stats = api.get("/api/chat/mistake-stats?profile=personal").json()
            self.assertEqual((stats["profile"], stats["questions"], stats["occurrences"]), ("test", 1, 1))
            detail = api.get("/api/chat/mistakes/" + attempt["id"]).json()
            self.assertEqual(detail["cards"][0]["context"], context)
            self.assertEqual(detail["evidence"], view["evidence"])
            self.assertEqual(api.get("/api/chat/mistakes/unknown").status_code, 404)
            self.assertEqual(preview["cards"][0]["context"], context)
            self.assertEqual(preview["evidence"], view["evidence"])
            self.assertIn("fact", preview["corrected"])
            self.assertNotIn("path", preview)
            self.assertTrue(api.post("/api/chat/messages", json=request).json()["replayed"])
            path = self.settings.mistake_database_path
            self.assertTrue(path.exists())
            self.assertFalse(path.with_name("mistakes.sqlite3").exists())
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT slot, occurrences FROM mistake_counts").fetchall(), [(1, 1)])
                snapshot = json.loads(db.execute("SELECT snapshot FROM attempts").fetchone()[0])
                self.assertEqual(snapshot["cards"][0]["context"], context)
                self.assertEqual(snapshot["evidence"], view["evidence"])
                self.assertEqual(snapshot["corrected"], preview["corrected"])
            self.assertEqual(len(self.calls), 1)

    def test_python_photo_keeps_original_actual_output_and_corrected_result(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI 未安装")
        code = "[文件名: double.py]\n```python\nnumber = int(input())  # 保存读入的整数\nprint(number * 2)\n```\n"
        reply = EXPLAIN_SOURCE.split("[文件名:")[0] + code + "```visionsoul-cases" + EXPLAIN_SOURCE.split("```visionsoul-cases")[1]
        request = self.photo_request({"language": "python", "template": "number = int(input())\nprint(___1___)\n",
                                      "answers": {"1": "number + 2"}, "uncertain": []}, reply)
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=False)):
            response = api.post("/api/chat/messages", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()["local_source"]
        self.assertEqual(source["python_check"]["status"], "passed")
        self.assertFalse(source["desktop_result_opened"])
        evidence = source["fill_review"][0][1]
        self.assertRegex(evidence, r"原始作答 · 输出不符\n[^\n]+预期 8｜实际 6")
        self.assertRegex(evidence, r"修正版（同一组用例） · 通过\n[^\n]+预期 8｜实际 8")
        self.assertEqual(len(self.calls), 1)

    def test_explanation_surfaces_two_prose_only_replies_as_delivery_error(self):
        self.answers.extend(["先把数乘以 2。", "仍然只提供思路。"])
        with self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True):
            response = api.post("/api/chat/messages", json={"request_id": "e" * 32, "message": "求一个整数的两倍。", "space": "explain"})
            self.assertEqual(response.status_code, 502)
            self.assertIn("缺少可提取的完整", response.json()["detail"])
            self.assertEqual(api.get("/api/chat/conversations?kind=all&space=explain").json(), [])
        self.assertEqual(len(self.calls), 2)

    def test_work_is_not_memory_source_and_cannot_extract(self):
        work = self.send(message="工作视频里有人说喜欢蓝色")
        with self.assertRaisesRegex(RoleConflict, "只能整理角色对话"):
            self.roles.extract(work["conversation_id"], "f" * 32)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.roles.store.memories(), [])
        with self.api() as api:
            self.assertEqual(api.get("/api/roles/xiaoling/sources").json(), [])
            rejected = api.post("/api/roles/xiaoling/extract", json={"conversation_id": work["conversation_id"], "request_id": "d" * 32})
            self.assertEqual(rejected.status_code, 409)

    def test_source_bound_memories_only_companion_sources_are_retrieved(self):
        work = self.send()
        companion = self.send("companion")
        self.roles.store.add_memory("fact", "工作来源不可引用暗号", conversation_id=work["conversation_id"])
        self.roles.store.add_memory("fact", "角色来源可引用暗号", conversation_id=companion["conversation_id"])
        self.roles.store.add_memory("fact", "旧来源待分类暗号", conversation_id="0" * 32)
        self.send("companion", message="记得暗号吗")
        self.assertIn("角色来源可引用暗号", self.serialized())
        self.assertNotIn("工作来源不可引用暗号", self.serialized())
        self.assertNotIn("旧来源待分类暗号", self.serialized())
        self.assertEqual(len(self.roles.store.memories()), 3)

    def test_api_status_lists_detail_and_default_are_scoped(self):
        work = self.send()
        companion = self.send("companion")
        with self.api() as api:
            with patch("app.api.routes.chat.RoleStore", side_effect=AssertionError("work status read role")):
                self.assertEqual(api.get("/api/chat/status?space=work").json()["name"], "解析助手")
            for space, result, other in [("work", work, companion), ("companion", companion, work)]:
                rows = api.get(f"/api/chat/conversations?kind=all&space={space}").json()
                self.assertEqual([row["id"] for row in rows], [result["conversation_id"]])
                self.assertEqual(api.get(f"/api/chat/conversations/{result['conversation_id']}?space={space}").status_code, 200)
                self.assertEqual(api.get(f"/api/chat/conversations/{other['conversation_id']}?space={space}").status_code, 409)
            self.assertEqual(api.get("/api/chat/conversations?kind=all").json()[0]["id"], companion["conversation_id"])
            self.assertEqual(api.get("/api/chat/conversations?space=invalid").status_code, 422)

    def test_legacy_migration_preserves_rows_until_explicit_classification(self):
        path = self.settings.chat_database_path
        cid = "e" * 32
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript("""CREATE TABLE conversations(id TEXT PRIMARY KEY,title TEXT NOT NULL,image_id TEXT,
                created_at TEXT NOT NULL,updated_at TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT,conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,content TEXT NOT NULL,image_id TEXT,created_at TEXT NOT NULL);""")
            conn.execute("INSERT INTO conversations VALUES(?,?,NULL,'then','then',1)", (cid, "旧话题"))
            conn.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,'user','保留原话','then')", (cid,))
        self.chat.store.initialize()
        self.chat.store.initialize()
        self.roles.store.add_memory("fact", "旧来源暗号", conversation_id=cid)
        with self.api() as api:
            self.assertEqual(api.get("/api/chat/conversations?kind=all&space=work").json(), [])
            self.assertEqual(api.get("/api/chat/conversations?kind=all&space=legacy").json()[0]["id"], cid)
            self.assertEqual(api.get(f"/api/chat/conversations/{cid}?space=work").status_code, 409)
            classified = api.post(f"/api/chat/conversations/{cid}/classify", json={"space": "work"})
            self.assertEqual(classified.status_code, 200)
            restored = api.get(f"/api/chat/conversations/{cid}?space=work").json()
            self.assertEqual(restored["messages"][0]["content"], "保留原话")
            self.assertFalse(restored["has_older"])
            self.assertEqual(api.post(f"/api/chat/conversations/{cid}/classify", json={"space": "companion"}).status_code, 409)
        self.send("companion")
        self.assertNotIn("旧来源暗号", self.serialized())
        self.assertEqual(len(self.roles.store.memories()), 1)

    def test_memory_cards_explain_disabled_legacy_and_work_sources(self):
        work = self.send()
        companion = self.send("companion")
        self.roles.store.add_memory("fact", "工作来源卡", conversation_id=work["conversation_id"])
        self.roles.store.add_memory("fact", "角色来源卡", conversation_id=companion["conversation_id"])
        self.roles.store.add_memory("fact", "旧来源卡", conversation_id="e" * 32)
        self.roles.store.add_memory("fact", "手动角色卡")
        with self.api() as api:
            enabled = {row["content"]: row["source_enabled"] for row in api.get("/api/roles/xiaoling/memories").json()}
        self.assertEqual(enabled, {"工作来源卡": False, "角色来源卡": True, "旧来源卡": False, "手动角色卡": True})

    def test_legacy_cannot_be_continued_or_extracted_before_classification(self):
        first = self.send()
        with self.chat.store.connection() as conn:
            conn.execute("UPDATE conversations SET space='legacy' WHERE id=?", (first["conversation_id"],))
        with self.assertRaises(DeepSeekError):
            self.send(conversation=first["conversation_id"])
        with self.assertRaises(RoleConflict):
            self.roles.extract(first["conversation_id"], "f" * 32)
        self.assertEqual(len(self.calls), 1)

    def video(self):
        path = Path(self.temp.name) / "clip.mp4"
        make_video(path)
        return self.chat.videos.upload(BytesIO(path.read_bytes())).video_id

    def test_video_structured_checklist_and_legacy_reply(self):
        from app.services.videos import _video_checklist
        from app.services.source_files import parse_task_checklist
        fields = parse_task_checklist(EXPLAIN_SOURCE)
        self.assertTrue(fields)
        body = "[文件名: main.c]\n```c\nint main(){}\n```"
        fields["输出格式要求"] = '输出 "逆序" 和数字'
        assembled = _video_checklist(body, fields)
        self.assertEqual(parse_task_checklist(assembled), fields)
        self.assertEqual(_video_checklist(assembled, fields), assembled)
        self.assertEqual(_video_checklist("[题意核对]{\n" + body, fields), assembled)
        self.assertEqual(_video_checklist(body, {}), body)
        with self.assertRaises(ValueError):
            _video_checklist(assembled, dict(fields, 输出格式要求="不同"))

    def test_video_slot_matches_exact_original_statement_only(self):
        from app.services.videos import _video_slot_check
        fill = dict(language="c", template="a[n-1-i] = /*[2]*/;", answers={"2":"a[i]"})
        obs = [{"frame_index":2, "description":"空2原答 a[n-1-i]=a[i];"}]
        self.assertEqual(_video_slot_check(fill, obs), (fill, set()))
        obs[0]["description"] = "空2原答 a[n-1-i]=temp;"
        self.assertEqual(_video_slot_check(fill, obs)[1], {2})

    def test_video_slot_conflicts_target_only_disputed_frames(self):
        from app.services.videos import _video_slot_check
        fill = {"answers":{"1":"i--;", "4":"count", "5":"a[i] > min"}, "uncertain":[]}
        observations = [{"frame_index":9, "description":"空1原答 i--"},
                        {"frame_index":12, "description":"填空4原答 count3，填空5原答 a[i] < min"}]
        checked, frames = _video_slot_check(fill, observations)
        self.assertEqual(frames, {12})
        self.assertEqual(checked["uncertain"], [4,5])
        self.assertEqual(fill["uncertain"], [])
        fixed = {"answers":{"1":"i--", "4":"count3", "5":"a[i]<min"}}
        self.assertEqual(_video_slot_check(fixed, observations), (fixed, set()))
        drift, _ = _video_slot_check(fixed, [], {1:"i++"})
        self.assertEqual(drift["uncertain"], [1])

    def test_video_slot_conflict_triggers_local_review_without_explicit_marker(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASI compiler unavailable")
        data = dict(language="c", template=PHOTO_FILL_TEMPLATE, answers={"1":"&number","2":"number"},
                    references={"1":"&number","2":"number * 2"})
        clear = {**result_payload(), "fill":data, "reply":EXPLAIN_SOURCE, "extra_note":"review"}
        clear["observations"][0]["description"] = "空2原答：`number`"
        first = {**clear, "fill":{**data, "answers":{"1":"&number","2":"number3"}}}
        self.answers.extend([json.dumps(first), json.dumps(clear)])
        request = dict(request_id="b"*32, space="explain", message="", video_id=self.video())
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            result = api.post("/api/chat/messages", json=request)
            self.assertEqual(result.status_code, 200, result.text[:200])
            src = result.json()["local_source"]
            self.assertEqual(src["fill_review_view"]["evidence"]["blanks"][1]["answer"], "number")
            self.assertTrue(api.post("/api/chat/messages", json=request).json()["replayed"])
        self.assertEqual(len(self.calls), 2)
        self.assertIn("已核对的原答数据", str(self.calls[1]["messages"][-1]["content"]))

    def test_video_condition_scope_and_unreadable_placeholder(self):
        from app.services.videos import _align_video_conditions, _video_slot_check
        data = dict(language="c", template="if(/*[1]*/) x++; if(/*[2]*/) y++;",
                    answers={"1": "if(__0__)", "2": "if(a[i] < min)"},
                    references={"1": "if(x > 0)", "2": "a[i] < min"})
        aligned = _align_video_conditions(data)
        checked, _ = _video_slot_check(aligned, [])
        self.assertEqual(checked["uncertain"], [1])
        self.assertEqual(checked["answers"]["2"], "a[i] < min")
        self.assertEqual(checked["references"]["1"], "x > 0")

    def test_video_recheck_suspect_operators_and_output_arguments(self):
        from app.services.videos import _suspect_video_slots
        from app.services.photo_fill import PhotoFill
        template = 'if(/*[1]*/) x++; printf("%d", /*[2]*/);'
        fill = PhotoFill("c", template, {1:"x % 7 = 3", 2:"0"}, frozenset(),
                         {1:"x % 7 == 2", 2:"total"}, frozenset({1,2}))
        self.assertEqual(_suspect_video_slots(fill), {1, 2})
        fill.answers.update({1:"x % 7 == 3", 2:"total"})
        self.assertEqual(_suspect_video_slots(fill), set())

    def test_video_history_conflict_requests_review_without_replacing_current_answer(self):
        from app.services.videos import _video_slot_check
        fill = {"answers":{"1":"x==2","2":"j ++;"}}
        obs = [{"frame_index":7, "description":"空1原答：`x==2`"}]
        checked, frames = _video_slot_check(fill, obs, previous={1:"x==3", 2:"j++"})
        self.assertEqual(frames, {7})
        self.assertEqual(checked["uncertain"], [1])
        self.assertEqual(checked["answers"]["1"], "x==2")

    def test_video_statement_boundary_and_invalid_transcription(self):
        from app.services.videos import _video_slot_check
        fill = dict(language="c", template="/*[1]*/", answers={"1":"i--"})
        self.assertEqual(_video_slot_check(fill, [], previous={1:"i--;"})[0]["uncertain"], [1])
        fill["template"] += ";"
        self.assertEqual(_video_slot_check(fill, [], previous={1:"i--;"})[0], fill)
        for value in ("// 填空5", "a{i} % 3 == 1"):
            fill["answers"]["1"] = value
            self.assertEqual(_video_slot_check(fill, [])[0]["uncertain"], [1])

    def test_video_reference_prose_requires_matching_source(self):
        from app.services.videos import _video_fill_record
        data = dict(language="c", answers={"5":"if(n%2==0)"},
                    references={"5":'if(n%2==1) 并接 printf("%d是奇数\\n",n);'})
        self.assertEqual(_video_fill_record(data, EXPLAIN_SOURCE), data)
        code = EXPLAIN_SOURCE.replace("return 0;", "if (n % 2 == 1) return 0;")
        self.assertEqual(_video_fill_record(data, code)["references"]["5"], "if(n%2==1)")

    def test_video_fill_broken_inline_recovers_from_structured_frames(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASI compiler unavailable")
        broken = '[图片填空]{"language":"c","template":"#include <stdio.h>\n'
        data = dict(language="c", template=PHOTO_FILL_TEMPLATE.splitlines(),
                    answers={"1":"&number","2":"number"}, references={"1":"&number","2":"number * 2"})
        first = {**result_payload(), "summary":"程序填空题", "reply":broken + EXPLAIN_SOURCE}
        first["observations"][0]["description"] = "空1和空2"
        self.answers.extend([json.dumps(first), json.dumps({**first, "fill":json.dumps(data)})])
        request = dict(request_id="a"*32, space="explain", message="", video_id=self.video())
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            result = api.post("/api/chat/messages", json=request)
            self.assertEqual(result.status_code, 200, result.text[:200])
            src = result.json()["local_source"]
            self.assertEqual(src["python_check"]["status"], "passed")
            self.assertEqual(src["fill_review_view"]["evidence"]["runs"][0]["cases"][0]["actual"].strip(), "4")
        self.assertEqual(len(self.calls), 2)

    def test_video_explanation_first_read_boundary(self):
        for seconds, expected in ((12, "high"), (13, "low")):
            with self.subTest(seconds=seconds):
                path = Path(self.temp.name) / f"clip-{seconds}.mp4"
                make_video(path, seconds=seconds)
                video = self.chat.videos.upload(BytesIO(path.read_bytes()))
                self.answers.append(json.dumps({**result_payload(), "reply": EXPLAIN_SOURCE}))
                start = len(self.calls)
                with self.api() as api:
                    response = api.post("/api/chat/messages", json=dict(request_id=f"{seconds:032d}",
                             space="explain", message="", video_id=video.video_id))
                self.assertEqual(response.status_code, 200, response.text[:200])
                parts = self.calls[start]["messages"][-1]["content"]
                self.assertEqual({part["image_url"]["detail"] for part in parts
                                  if part["type"] == "image_url"}, {expected})

    def test_video_explanation_short_high_then_focused_fill_wasi_and_replay(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASI compiler unavailable")
        data = dict(language="c", template=PHOTO_FILL_TEMPLATE, answers={"1":"&number","2":"number"},
                    references={"1":"&number","2":"number * 2"})
        why = "上面读入的 number 还没有翻倍，直接打印会保留原值，需要在打印前乘二。"
        data["contexts"] = {"2": why}
        self.answers.append(json.dumps({**result_payload(), "reply":"[需看清画面: 1–3 秒]\n代码比较符模糊"}))
        self.answers.append(json.dumps({**result_payload(), "fill":data, "reply":EXPLAIN_SOURCE}))
        request = dict(request_id="f"*32, space="explain", message="", video_id=self.video())
        with (self.api() as api, patch("app.api.routes.chat.is_local_browser", return_value=True),
              patch("app.services.local_ide.open_source_editor", return_value=("saved", "已保存")),
              patch("app.services.local_ide.show_sandbox_result", return_value=True)):
            result = api.post("/api/chat/messages", json=request)
            self.assertEqual(result.status_code, 200, result.text[:200])
            src = result.json()["local_source"]
            self.assertEqual(src["python_check"]["status"], "passed")
            self.assertEqual(src["fill_review_view"]["evidence"]["runs"][0]["cases"][0]["actual"].strip(), "4")
            self.assertEqual(src["fill_review_view"]["cards"][0]["ai_context"], why)
            self.assertTrue(api.post("/api/chat/messages", json=request).json()["replayed"])
        with closing(sqlite3.connect(self.settings.mistake_database_path)) as db:
            self.assertEqual(db.execute("SELECT slot, occurrences FROM mistake_counts").fetchall(), [(2, 1)])
        self.assertEqual(len(self.calls), 2)
        details = [{part["image_url"]["detail"] for part in call["messages"][-1]["content"]
                    if part["type"] == "image_url"} for call in self.calls]
        self.assertEqual(details[0], {"high"})
        self.assertIn("high", details[1])

    def test_video_prompts_reports_and_followups_do_not_cross_spaces(self):
        vid = self.video()
        self.roles.store.add_memory("preference", "角色专用暗号青苹果")
        with patch("app.services.chat.RoleStore", side_effect=AssertionError("work video read role")):
            work = self.send(video_id=vid, message="工作专用配文")
        self.assertTrue(self.calls[-1]["messages"][0]["content"].startswith(WORK_PROMPT))
        self.assertNotIn("角色专用暗号青苹果", self.serialized())
        self.assertTrue(work["video_context"]["observations"])
        companion = self.send("companion", video_id=vid, message="角色专用配文")
        self.assertIn("角色专用暗号青苹果", self.serialized())
        self.assertNotIn("工作专用配文", self.serialized())
        self.assertEqual(len(self.calls), 2)  # 同素材新空间不能复用旧综合缓存。
        self.send(conversation=work["conversation_id"], message="刚才看到了什么")
        self.assertNotIn("角色专用配文", self.serialized())
        self.assertNotIn("角色专用暗号青苹果", self.serialized())
        self.assertFalse(any(isinstance(item["content"], list) for item in self.calls[-1]["messages"]))
        self.assertEqual(companion["space"], "companion")

    def test_explicit_inspect_and_debug_use_current_space_policy(self):
        vid = self.video()
        work = self.send(video_id=vid)
        self.roles.store.add_memory("preference", "角色检查暗号")
        captured = []
        def inspect(service, video_id, message, history, memory_text, **kwargs):
            captured.append((service.prompt, memory_text, kwargs))
            return work["video_context"], ModelReply(answer="检查回答", model="deepseek-flash")
        with patch.object(VideoService, "inspect", inspect):
            self.send(conversation=work["conversation_id"], inspect_video=True)
            self.send(conversation=work["conversation_id"], debug_code=True)
            self.send("companion", video_id=vid, inspect_video=True)
        self.assertTrue(all(WORK_PROMPT in row[0] and not row[1] for row in captured[:2]))
        self.assertIn("角色检查暗号", captured[2][1])

    def test_preview_metadata_does_not_return_legacy_persona_result(self):
        vid = self.video()
        old = VideoService(self.settings, self.client)
        old.analyze(vid)
        self.assertIsNotNone(old.info(vid).result)
        with self.api() as api:
            data = api.get(f"/api/videos/{vid}").json()
            self.assertIsNone(data["result"])
        first = self.send(video_id=vid)
        self.assertEqual(first["space"], "work")
        self.assertEqual(len(self.calls), 2)
