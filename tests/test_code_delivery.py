"""交付提示词必须写明填空类题目的复现要求。"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.local_ide import CODE_DELIVERY_TASK
from app.services.source_files import parse_task_checklist


def checklist(*, inputs="无输入", edge="无", calculation="按题面计算",
              output="控制台输出，末行换行") -> str:
    return "[题意核对]" + json.dumps({
        "输入来源与字段": inputs, "异常与边界规则": edge,
        "计算与统计口径": calculation, "输出格式要求": output,
    }, ensure_ascii=False) + "\n"


class DeliveryPromptTests(unittest.TestCase):
    def test_fill_in_the_blank_rule_is_present(self):
        for phrase in ("填空/补全类代码题", "原样复现骨架", "保留原有", "注释文字与待填标记",
                       "不要另写一份全新的程序", "C 和 Python"):
            self.assertIn(phrase, CODE_DELIVERY_TASK)

    def test_language_scope_is_python_and_c(self):
        for filename in ("main.c", "main.py"):
            self.assertIn(filename, CODE_DELIVERY_TASK)
        self.assertNotIn("main.cpp", CODE_DELIVERY_TASK)
        self.assertIn("C++ 等其他语言", CODE_DELIVERY_TASK)
        self.assertIn("当前版本支持 Python 和 C，是否可以改用其中一种？", CODE_DELIVERY_TASK)

    def test_checklist_is_required_before_source_not_inside_it(self):
        fence = chr(96) * 3
        source = f"[文件名: main.py]\n{fence}python\nprint(1)\n{fence}"
        self.assertEqual(parse_task_checklist(checklist() + source)["输入来源与字段"], "无输入")
        self.assertIsNone(parse_task_checklist(source + "\n" + checklist()))
        self.assertIsNone(parse_task_checklist('[题意核对]{"输入来源与字段":"无"}\n' + source))


if __name__ == "__main__":
    unittest.main()
