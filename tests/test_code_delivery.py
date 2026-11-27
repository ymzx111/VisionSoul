"""交付提示词必须写明填空类题目的复现要求。"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.local_ide import CODE_DELIVERY_TASK
from app.services.source_files import parse_task_checklist, validate_task_checklist
from app.services.task_requirements import input_delimiter, needs_delimiter_confirmation


def checklist(*, inputs="无输入", edge="无", calculation="按题面计算",
              output="控制台输出，末行换行", delimiter=None) -> str:
    delimiter = delimiter or input_delimiter(inputs) or ("无" if inputs == "无输入" else "空白")
    return "[题意核对]" + json.dumps({
        "输入来源与字段": inputs, "字段分隔符": delimiter,
        "输入样例结构": "不适用" if delimiter == "无" else "题干：按指定字段顺序逐行输入",
        "异常与边界规则": edge,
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
        with self.assertRaisesRegex(ValueError, "缺少 字段分隔符、输入样例结构"):
            validate_task_checklist('[题意核对]{"输入来源与字段":"无"}\n' + source)

    def test_input_delimiter_distinguishes_column_names_from_input_rows(self):
        self.assertTrue(needs_delimiter_confirmation("每行四列 id,ready,duration,priority。输出用空格分隔。"))
        self.assertEqual(input_delimiter("四列 id,ready,duration,priority。\n样例输入：A,0,1,3\n"), "逗号")
        self.assertEqual(input_delimiter("输入字段分隔符改为英文逗号。"), "逗号")
        self.assertTrue(needs_delimiter_confirmation("输入用英文逗号分隔。\n样例输入：A 0 1 3\n"))


if __name__ == "__main__":
    unittest.main()
