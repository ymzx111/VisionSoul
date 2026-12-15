"""交付提示词必须写明填空类题目的复现要求。"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.file_row_check import FileRowCheck
from app.services.local_ide import CODE_DELIVERY_TASK, reuses_model_expectations, row_acceptance, split_model_cases
from app.services.sample_review import with_file_example
from app.services.source_files import parse_generated_code_or_infer
from app.services.source_files import parse_task_checklist, validate_task_checklist
from app.services.task_requirements import explicit_anchor_edits, input_delimiter, needs_delimiter_confirmation, revised_anchor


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

    def test_only_matching_leading_checklist_is_removed_from_source(self):
        fence = chr(96) * 3
        prefix = checklist() + "[文件名: main.c]\n" + fence + "c\n"
        source = 'int main(void){ /* [题意核对] */ return 0; }\n'
        self.assertEqual(parse_generated_code_or_infer(prefix + checklist() + source + fence)[1], source)
        with self.assertRaises(ValueError):
            parse_generated_code_or_infer(prefix + checklist(calculation="另一题") + source + fence)

    def test_checklist_is_required_before_source_not_inside_it(self):
        fence = chr(96) * 3
        source = f"[文件名: main.py]\n{fence}python\nprint(1)\n{fence}"
        self.assertEqual(parse_task_checklist(checklist() + source)["输入来源与字段"], "无输入")
        for separator in ("：", ": "):
            decorated = checklist().replace("[题意核对]", "[题意核对]" + separator)
            self.assertEqual(validate_task_checklist(decorated + source), validate_task_checklist(checklist() + source))
        self.assertIsNone(parse_task_checklist(source + "\n" + checklist()))
        self.assertIsNone(parse_task_checklist('[题意核对]{"输入来源与字段":"无"}\n' + source))
        with self.assertRaisesRegex(ValueError, "缺少 字段分隔符、输入样例结构"):
            validate_task_checklist('[题意核对]{"输入来源与字段":"无"}\n' + source)

    def test_input_delimiter_distinguishes_column_names_from_input_rows(self):
        self.assertTrue(needs_delimiter_confirmation("每行四列 id,ready,duration,priority。输出用空格分隔。"))
        self.assertEqual(input_delimiter("四列 id,ready,duration,priority。\n样例输入：A,0,1,3\n"), "逗号")
        self.assertEqual(input_delimiter("输入字段分隔符改为英文逗号。"), "逗号")
        self.assertTrue(needs_delimiter_confirmation("输入用英文逗号分隔。\n样例输入：A 0 1 3\n"))


    def test_mixed_delimiter_and_complete_wider_fence(self):
        fence = chr(96) * 3
        answer = (checklist(inputs="标准输入", delimiter="外层：竖线，内层：英文逗号")
                  + f"[文件名: main.py]\n[逐行验收]\n{fence}\nprint(1)\n{fence}" + chr(96))
        self.assertEqual(validate_task_checklist(answer)["字段分隔符"], "外层：竖线，内层：英文逗号")
        self.assertEqual(parse_generated_code_or_infer(answer), ("main.py", "print(1)\n"))
        with self.assertRaisesRegex(ValueError, "截断"):
            parse_generated_code_or_infer(answer.rsplit("\n", 1)[0])

    def test_file_example_validation_requires_current_input_shape(self):
        fence = chr(96) * 3
        answer = (checklist(inputs="授权文件", delimiter="逗号") + f"[文件名: main.py]\n{fence}python\nprint(1)\n{fence}")
        example = {
            "sample_file": {"filename": "routes.csv", "content": "a,1\nBAD\nb,2\n"},
            "expected": "BAD 1\nCOUNT 2\n", "checks": ["第2行缺列，另两行有效"],
            "row_check": {"delimiter": ",", "field_count": 2, "header": "none", "bad_row": 2,
                          "warning": "BAD 1", "after_bad": "COUNT 2"},
        }
        anchor = {"字段分隔符": "逗号", "输入样例结构": "题干：每行两列，无表头"}
        accepted = with_file_example(answer, example, anchor, bad_required=True)
        self.assertIsNotNone(accepted)
        _, test = split_model_cases(accepted)
        self.assertIsNone(row_acceptance(accepted, test, required=True)[1])
        self.assertIsNone(with_file_example(answer, example, {**anchor, "输入样例结构": "题干：每行三列"},
                                            bad_required=True))
        self.assertIsNone(with_file_example(answer, example, {**anchor, "输入样例结构": "题干：表头 route,distance"},
                                            bad_required=True))
        self.assertNotIn("输入来源与字段", explicit_anchor_edits("只更正异常规则，第三列为空时默认为0。"))
        schema = FileRowCheck.model_validate(example["row_check"])
        self.assertIsNotNone(schema.sample_problem(test.approved_file.content, "BAD 10\nCOUNT 2\n"))

    def test_anchor_removes_old_order_and_keeps_unmentioned_output_file(self):
        saved = {"计算与统计口径": "按和降序，极差降序", "输出格式要求": "写入 report.txt，按和降序"}
        model = {"计算与统计口径": "按和升序，极差降序", "输出格式要求": "控制台"}
        edit = "只反转求和的主排序，改为 sum 升序。极差仍降序。"
        self.assertEqual(revised_anchor(saved, model, explicit_anchor_edits(edit), edit),
                         {"计算与统计口径": "按和升序，极差降序", "输出格式要求": "写入 report.txt，按和升序"})

    def test_old_sample_pairs_are_detected_after_edit_even_with_a_new_name(self):
        fence = chr(96) * 3
        source = f"[文件名: main.py]\n{fence}python\nprint(input())\n{fence}\n"
        def reply(case):
            return source + f"{fence}visionsoul-cases\n{json.dumps([case])}\n{fence}"
        old = {"stdin": "2", "expected": "2", "name": "old"}
        self.assertTrue(reuses_model_expectations(reply(old), reply({**old, "name": "new"})))
        self.assertFalse(reuses_model_expectations(reply(old), reply({**old, "expected": "4"})))

    def test_one_source_accepts_a_note_after_the_filename(self):
        fence = chr(96) * 3
        header = "[语言: C语言]\n[文件名: main.c]\n"
        source = f"{fence}c\nint main(void) {{ return 0; }}\n{fence}"
        text = header + "按下列源码运行。\n" + source
        self.assertEqual(parse_generated_code_or_infer(text), ("main.c", "int main(void) { return 0; }\n"))
        with self.assertRaises(ValueError):
            parse_generated_code_or_infer(text + "\n" + source)


if __name__ == "__main__":
    unittest.main()
