"""复盘四类多轮改码，使用独立预期核对保存的锚点和沙箱输出。"""
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_chat import ChatService, ModelReply, Settings, TestClient, app, checklist, get_chat_service, get_settings
from app.services.source_files import validate_task_checklist


def source_reply(header, code, language="python", cases=None):
    extension = "py" if language == "python" else "c"
    reply = f"{header}[文件名: main.{extension}]\n```{language}\n{code.rstrip()}\n```\n"
    if cases is not None:
        reply += f"```visionsoul-cases\n{json.dumps(cases, ensure_ascii=False)}\n```\n"
    return reply


SLOW_ROUTES = '''import re
import sys

bad = total = 0
routes = {{}}
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    match = re.fullmatch(r"(/[a-z]+);([0-9]{{1,5}});([0-9]{{3}})", line)
    if not match or int(match[2]) > 10000 or not 100 <= int(match[3]) <= 599:
        bad += 1
        continue
    route, ms, status = match[1], int(match[2]), int(match[3])
    if 200 <= status <= 299 and ms >= {threshold}:
        routes.setdefault(route, []).append(ms)
        total += ms
print(f"BAD {{bad}}")
details = "".join(f"{{route}} {{len(values)}} {{max(values)}}\\n" for route, values in sorted(routes.items()))
{output}
'''

VOLUNTEERS = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
typedef struct { char name[13]; int score; char group; } Person;
int compare(const void *a, const void *b) {
    const Person *left = a, *right = b;
    if (left->score != right->score) return right->score - left->score;
    return NAME_DIRECTION * strcmp(left->name, right->name);
}
int main(void) {
    Person people[100];
    int size = 0, bad = 0, admitted = 0, quota[] = {A_QUOTA, 1};
    char line[140];
    while (fgets(line, sizeof line, stdin) && size < 100) {
        if (strspn(line, " \t\r\n") == strlen(line)) continue;
        Person row;
        char extra;
        if (sscanf(line, "%12s %d %c %c", row.name, &row.score, &row.group, &extra) != 3 ||
            row.score < 0 || row.score > 100 || (row.group != 'A' && row.group != 'B')) {
            ++bad; continue;
        }
        int valid = 1;
        for (size_t i = 0; row.name[i]; ++i) if (!isalpha((unsigned char)row.name[i])) valid = 0;
        for (int i = 0; i < size; ++i) if (!strcmp(people[i].name, row.name)) valid = 0;
        if (valid) people[size++] = row;
        else ++bad;
    }
    qsort(people, size, sizeof(Person), compare);
    printf("BAD %d\n", bad);
    for (int i = 0; i < size; ++i) {
        int group = people[i].group - 'A';
        int ok = quota[group] > 0;
        quota[group] -= ok;
        admitted += ok;
        printf("%s %s\n", people[i].name, ok ? "OK" : "WAIT_LABEL");
    }
    printf("COUNT %d\n", admitted);
    return 0;
}
'''

RECYCLE = '''import os
import re

bad = duplicates = 0
seen = set()
groups = {{}}
with open(os.getenv("VISIONSOUL_DATA_FILE", "recycle.txt"), encoding="utf-8") as data:
    next(data)
    for raw in data:
        line = raw.strip()
        if not line:
            continue
        match = re.fullmatch(r"([0-9]{{2}})\\|([ABC])\\|([0-9]+)\\|([0-9]+)", line)
        if not match or not 0 <= int(match[4]) <= int(match[3]) <= 1000:
            bad += 1
            continue
        job, kind = match[1], match[2]
        if job in seen:
            duplicates += 1
            continue
        seen.add(job)
        net = int(match[3]) - int(match[4])
        if net >= {threshold}:
            count, mass = groups.get(kind, (0, 0))
            groups[kind] = count + 1, mass + net
print(f"BAD {{bad}}\\nDUP {{duplicates}}")
for kind in sorted(groups, key={order}):
    count, mass = groups[kind]
    print(kind, count, {display})
print("TOTAL", sum(mass for _, mass in groups.values()))
'''

WINDOWS = r'''#include <stdio.h>
int main(void) {
    int values[100], previous = -1, first = -1, bad = 0;
    for (int i = 0; i < 100; ++i) values[i] = -1;
    char line[80];
    while (fgets(line, sizeof line, stdin)) {
        int slot, value;
        char extra;
        if (sscanf(line, " %d|%d %c", &slot, &value, &extra) != 2 ||
            slot <= previous || slot > 99 || value < 0 || value > 9) { ++bad; continue; }
        if (first < 0) first = slot;
        values[slot] = value;
        previous = slot;
    }
    if (FILL_GAPS) for (int i = first; i <= previous && i >= 0; ++i) if (values[i] < 0) values[i] = 0;
    int best = -1, best_sum = 0, best_spread = 0;
    for (int i = first; i >= 0 && i + WIDTH - 1 <= previous; ++i) {
        int sum = 0, min = 9, max = 0, valid = 1;
        for (int j = i; j < i + WIDTH; ++j) {
            int value = values[j];
            if (value < 0) { valid = 0; break; }
            sum += value;
            if (value < min) min = value;
            if (value > max) max = value;
        }
        if (valid && (best < 0 || sum SUM_ORDER best_sum || (sum == best_sum && max - min > best_spread))) {
            best = i; best_sum = sum; best_spread = max - min;
        }
    }
    printf("BAD %d\n", bad);
    if (best < 0) puts("BEST -");
    else printf("BEST %d %d %d %d\n", best, best + WIDTH - 1, best_sum, best_spread);
    return 0;
}
'''


class ChatAnchorRevisions(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="visionsoul-anchor-test-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.settings = Settings(_env_file=None, chat_context_turns=1, chat_context_chars=2000,
                                 chat_database_path=root / "chat.sqlite3", local_source_workspace=root / "workspace")
        self.service = ChatService(self.settings)
        self.enterContext(patch.object(self.service.client, "complete", side_effect=self.complete))
        self.enterContext(patch.dict(app.dependency_overrides, {
            get_settings: lambda: self.settings, get_chat_service: lambda: self.service,
        }))
        self.enterContext(patch("app.api.routes.chat.is_local_browser", return_value=True))
        self.enterContext(patch("app.services.local_ide.launch_ide"))
        self.enterContext(patch("app.services.local_ide.show_sandbox_result", return_value=False))
        self.http = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8765"))
        self.topic = None
        self.request = 0

    def complete(self, messages, **options):
        if self.on_model:
            self.on_model(messages, options)
        answer = self.review_reply if options.get("json_mode") else self.reply
        return ModelReply(answer=answer, model="test")

    def send(self, message, reply, *, on_model=None, status=200, local=False, review_reply="{}"):
        self.reply, self.on_model, self.review_reply = reply, on_model, review_reply
        self.request += 1
        response = self.http.post("/api/chat/messages", json={
            "space": "work", "conversation_id": self.topic, "request_id": f"{self.request:032x}",
            "message": message, "open_in_ide": local,
        })
        self.assertEqual(response.status_code, status, response.text)
        self.topic = response.json().get("conversation_id", self.topic)
        self.service = ChatService(self.settings, self.service.client)
        return response.json()

    def anchor(self):
        return json.loads(self.service.store.get(self.topic)["task_anchor"])

    def expect_anchor(self, **fields):
        def check(messages, options):
            if options.get("json_mode"):
                return
            prompt = messages[0]["content"]
            anchor = self.anchor()
            for field, fragments in fields.items():
                for fragment in fragments:
                    self.assertIn(fragment, anchor[field])
                self.assertIn(json.dumps(anchor[field], ensure_ascii=False), prompt)
        return check

    def rerun(self, turn, **test):
        result = self.http.post("/api/chat/sandbox-runs", json={
            "run_id": turn["local_source"]["sandbox_run_id"], "open_result_window": False, **test,
        }).json()
        self.assertEqual((result["status"], result["stdout"]), ("passed", test["expected"]), result)
        return result

    def require_python(self):
        if not find_spec("wasmtime") or not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("需要 Python WASI")

    def require_c(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("需要 C WASI 编译器")

    def test_r2_t07_threshold_then_split_then_txt_tail(self):
        self.require_python()
        header = checklist(inputs="标准输入，三列 route;ms;status", delimiter="分号", edge="空行忽略，非法行计 BAD 后继续",
                           calculation="状态200–299且耗时≥100，按 route 升序归集",
                           output="控制台先输出 BAD n，再逐行 route 入选数 最大耗时，不生成文件")
        stdout = 'print(details, end="")'
        txt = 'with open("slow_routes.txt", "w", encoding="utf-8") as report:\n    report.write(details)'
        self.send("编写 Python 程序。标准输入以分号分隔。", source_reply(header, SLOW_ROUTES.format(threshold=100, output=stdout)))
        stale = [{"name": "仅统计200-299", "stdin": "/x;100;199\n/x;100;300\n/x;100;200\n", "expected": "BAD 0\n/x 1 100\n"}]
        changed = self.send("只把纳入耗时门槛改为大于等于150。保留原输入、状态范围、异常处理和输出。",
                            source_reply(header, SLOW_ROUTES.format(threshold=150, output=stdout), cases=stale), local=True,
                            on_model=self.expect_anchor(计算与统计口径=("大于等于150", "状态200–299")))
        self.assertNotIn("≥100", self.anchor()["计算与统计口径"])
        self.assertEqual(changed["local_source"]["python_check"]["status"], "mismatch")
        moved = self.send("只改输出格式：控制台保留 BAD 行。明细原样写入唯一 TXT 文件 slow_routes.txt。门槛150及读取规则不变。",
                          source_reply(header, SLOW_ROUTES.format(threshold=150, output=txt)), local=True,
                          on_model=self.expect_anchor(输出格式要求=("控制台保留 BAD 行", "slow_routes.txt")))
        self.assertEqual(moved["local_source"]["python_check"]["status"], "awaiting_input")

        data = "/a;120;200\n/b;155;204\n/a;160;201\n/b;150;200\n/a;200;404\n"
        current = [{"name": "验收", "stdin": data, "expected": "BAD 0\n"}]
        edit = "只在 slow_routes.txt 的原明细末尾追加一行 TIME n，n 为所有入选记录的耗时之和。保留其余行为。"
        missing_tail = self.send(edit, source_reply(header, SLOW_ROUTES.format(threshold=150, output=txt), cases=current),
                                 local=True, on_model=self.expect_anchor(输出格式要求=("slow_routes.txt", "追加一行 TIME n")))
        self.assertIn("TXT 最后应按最新要求输出 TIME 行", missing_tail["local_source"]["python_check"]["detail"])
        rejected = self.http.post("/api/chat/sandbox-runs", json={
            "run_id": missing_tail["local_source"]["sandbox_run_id"], "open_result_window": False,
            "stdin": data, "expected": "BAD 0\n",
        }).json()
        self.assertEqual(rejected["status"], "failed")
        self.assertIn("TXT 最后应按最新要求输出 TIME 行", rejected["detail"])
        self.assertIsNone(rejected["output_path"])
        final = self.send("请按当前要求重新给出完整源码。",
                          source_reply(header, SLOW_ROUTES.format(threshold=150, output=txt + '\n    report.write(f"TIME {total}\\n")')), local=True,
                          on_model=self.expect_anchor(输出格式要求=("slow_routes.txt", "追加一行 TIME n"), 计算与统计口径=("大于等于150",)))
        self.assertEqual(validate_task_checklist(final["assistant_message"]["content"]), self.anchor())
        result = self.rerun(final, stdin=data, expected="BAD 0\n")
        report = Path(result["output_path"])
        self.assertEqual((report.name, report.read_text(encoding="utf-8")), ("slow_routes.txt", "/a 1 160\n/b 2 155\nTIME 465\n"))

    def test_r2_t08_quota_tie_break_and_wait_label(self):
        self.require_c()
        header = checklist(inputs="标准输入，各行 person score group", edge="非法行计 BAD 后继续",
                           calculation="分数降序、姓名 ASCII 升序，各组限额1人",
                           output="屏幕 BAD n，逐行 person OK 或 person WAIT，末行 COUNT 录取人数")

        def reply(quota=1, direction=1, label="WAIT", cases=None):
            code = VOLUNTEERS.replace("A_QUOTA", str(quota)).replace("NAME_DIRECTION", str(direction)).replace("WAIT_LABEL", label)
            return source_reply(header, code, "c", cases)

        self.send("编写 C 程序。标准输入以空白符分隔。", reply())
        self.send("只把 A 组录取人数上限改为2，B 组仍为1。保留其余所有规则。", reply(quota=2),
                  on_model=self.expect_anchor(计算与统计口径=("A 组限额 2 人", "B 组限额 1 人")))
        self.assertNotIn("各组限额1人", self.anchor()["计算与统计口径"])
        self.send("只把同分排序改为姓名 ASCII 降序。分数降序和 A 组2人、B 组1人的上限保留。", reply(2, -1),
                  on_model=self.expect_anchor(计算与统计口径=("分数降序", "姓名 ASCII 降序", "B 组限额 1 人")))
        self.assertNotIn("姓名 ASCII 升序", self.anchor()["计算与统计口径"])
        cases = [{"name": "含非法行", "stdin": "Tom 88 A\nA1 70 A\nAnn 200 B\nBen 60 C\nTom 50 B\nLucy 75 B\n",
                  "expected": "BAD 4\nTom OK\nLucy STANDBY\nCOUNT 1\n"}]
        final = self.send("只把输出中的等待标签 WAIT 改成 STANDBY，保留已更改的组限额、排序以及末行 COUNT。",
                          reply(2, -1, "STANDBY", cases), local=True,
                          on_model=self.expect_anchor(计算与统计口径=("A 组", "姓名 ASCII 降序"), 输出格式要求=("STANDBY", "COUNT")))
        self.assertEqual(final["local_source"]["python_check"]["status"], "mismatch")
        result = self.rerun(final, stdin="Ann 80 A\nBo 80 A\nCat 90 B\nDan 70 A\nEve 60 B\n",
                            expected="BAD 0\nCat OK\nBo OK\nAnn OK\nDan STANDBY\nEve STANDBY\nCOUNT 3\n")
        self.assertIsNone(result["output_path"])

    def test_r2_t09_file_review_uses_new_filter_sort_and_precision(self):
        self.require_python()
        header = checklist(inputs="授权文件 recycle.txt", delimiter="竖线", edge="坏行累计后继续，合法重复计 DUP",
                           calculation="净重=gross−tare，去重后允许零克，按 kind 升序",
                           output="BAD、DUP、按 kind 升序输出明细净重克数、TOTAL 整克")
        sample = {"sample_file": {"filename": "recycle.txt", "content": "job|kind|gross|tare\n01|A|150|50\nbroken\n02|B|250|50\n"},
                  "stdin": "", "expected": "BAD 1\nDUP 0\nA 1 100\nB 1 200\nTOTAL 300\n",
                  "row_check": {"delimiter": "|", "field_count": 4, "header": "columns", "bad_row": 2,
                                "warning": "BAD 1", "after_bad": "B 1 200"}}

        def reply(threshold=0, order="None", display="mass", cases=sample):
            return source_reply(header + "[逐行验收]\n", RECYCLE.format(threshold=threshold, order=order, display=display), cases=cases)

        self.send("编写 Python 程序，从授权 recycle.txt 读取。以竖线分隔，表头 job|kind|gross|tare。坏行累计后继续。", reply())
        self.send("只把纳入口径改为净重至少100克。合法工单的去重与 DUP 统计先做，未纳入的合法工单不计 BAD。保留输入及输出。",
                  reply(100), on_model=self.expect_anchor(计算与统计口径=("净重至少100克", "去重与 DUP 统计先做")))

        sorted_sample = {**sample, "expected": "BAD 1\nDUP 0\nB 1 200\nA 1 100\nTOTAL 300\n"}
        order = "lambda kind: (-groups[kind][1], kind)"
        bad_sample = {**sample, "sample_file": {**sample["sample_file"], "content": "01|A|150|50\nbroken\n02|B|250|50\n"}}
        reviewed_anchors = []

        def check_review(messages, options):
            if options.get("json_mode"):
                reviewed_anchors.append(json.loads(messages[1]["content"])["本版清单"])

        sorted_turn = self.send("只把分类明细排序改为按汇总净重降序，同重量仍按分类字母升序。保留100克过滤阈值和其他规则。",
                                reply(100, order, cases=bad_sample), local=True, on_model=check_review,
                                review_reply=json.dumps(sorted_sample, ensure_ascii=False))
        self.assertEqual(reviewed_anchors, [self.anchor()])
        self.assertIn("汇总净重降序，同重量仍按分类字母升序", reviewed_anchors[0]["计算与统计口径"])
        self.assertEqual(sorted_turn["local_source"]["python_check"]["status"], "awaiting_file")

        display = 'f"{mass / 1000:.3f}"'
        final_sample = {**sample, "expected": "BAD 1\nDUP 0\nB 1 0.200\nA 1 0.100\nTOTAL 300\n",
                        "row_check": {**sample["row_check"], "after_bad": "B 1 0.200"}}
        final = self.send("只改分类明细的每类净重显示，改成千克且固定三位小数。明细排序仍用未转换总克数，TOTAL 行仍输出整克。输入、过滤、去重等保持。",
                          reply(100, order, display, final_sample), local=True,
                          on_model=self.expect_anchor(计算与统计口径=("汇总净重降序", "净重至少100克"), 输出格式要求=("固定三位小数", "TOTAL 整克")))
        data = "job|kind|gross|tare\n01|A|120|30\n02|B|500|200\n03|A|250|130\n02|C|500|0\n04|C|130|30\n"
        self.assertEqual(final["local_source"]["python_check"]["status"], "awaiting_file")
        result = self.rerun(final, approved_file={"filename": "recycle.txt", "content": data},
                            expected="BAD 0\nDUP 1\nB 1 0.300\nA 1 0.120\nC 1 0.100\nTOTAL 520\n")
        self.assertIsNone(result["output_path"])

    def test_r3_t08_width_survives_invalid_checklist_and_sort_survives_prose(self):
        self.require_c()
        header = checklist(inputs="标准输入，slot|value", delimiter="竖线", edge="坏行后继续，缺时刻会切断窗口",
                           calculation="恰含3个连续时刻的窗口，求和降序、极差降序、起始时刻升序",
                           output="BAD n，BEST start end sum spread")

        def reply(width, order, fill, model_header=header, cases=None):
            code = WINDOWS.replace("WIDTH", str(width)).replace("SUM_ORDER", order).replace("FILL_GAPS", str(fill))
            return source_reply(model_header, code, "c", cases)

        self.send("编写 C 程序。标准输入以竖线分隔。", reply(3, ">", 0))
        self.send("只把窗口宽度从3改成2，现有排序和数据校验保持。", reply(2, ">", 0, "[题意核对]{}\n"), status=502,
                  on_model=self.expect_anchor(计算与统计口径=("恰含2个", "求和降序")))
        self.assertEqual(len(self.service.store.messages(self.topic)), 2)

        self.send("只反转求和的主排序，改为 sum 升序。极差仍降序，起始时刻仍升序，宽度仍为2。", "收到，会按新规则修改。",
                  on_model=self.expect_anchor(计算与统计口径=("恰含2个", "求和升序", "极差降序", "起始时刻升序")))
        sample = [{"name": "边界之间有缺口", "stdin": "1|5\n4|2\n", "expected": "BAD 0\nBEST 3 4 2 2\n"}]
        final = self.send("只改变缺失时刻的处理：在第一个和最后一个合法 slot 之间把缺失时刻以 value=0 补齐，包括位置边界之间的缺口，不扩展首尾。其余校验、2格宽度与排序均保持。",
                          reply(2, "<", 1, cases=sample), local=True,
                          on_model=self.expect_anchor(异常与边界规则=("value=0 补齐", "不扩展首尾"), 计算与统计口径=("恰含2个", "求和升序", "极差降序")))
        self.assertNotIn("切断窗口", self.anchor()["异常与边界规则"])
        check = final["local_source"]["python_check"]
        self.assertEqual((check["status"], check["case_results"][0]["stdout"]), ("mismatch", "BAD 0\nBEST 2 3 0 0\n"))
        result = self.rerun(final, stdin="0|8\nx\n1|10\n2|4\n2|0\n1|5\n3|4\n4|6\n", expected="BAD 4\nBEST 1 2 4 4\n")
        self.assertIsNone(result["output_path"])
