import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.mistake_memory import confirmed_cards
from app.services.source_files import TASK_CHECKLIST_FIELDS, validate_task_checklist


class PythonFillFreezeTests(unittest.TestCase):
    def checklist(self, delimiter, lang="python"):
        fields = dict.fromkeys(TASK_CHECKLIST_FIELDS, "未指定")
        fields.update(字段分隔符=delimiter, 输入样例结构="题干：两行整数")
        return validate_task_checklist("[题意核对]" + json.dumps(fields) + "\n```" + lang + "\n")

    def test_multiline_delimiters(self):
        for text in ("换行与空白", "换行（n与列表之间），空白（列表元素之间）", "空格和换行",
                     "第一行换行，第二行空白"):
            self.assertEqual(self.checklist(text)["字段分隔符"], text)
        for text, lang in (("换行与未知", "python"), ("换行与空白", "c")):
            with self.assertRaises(ValueError):
                self.checklist(text, lang)

    def test_only_verified_python_indentation_is_kept(self):
        row = dict(id=5, answer="    other += 1", classification="located",
                   supporting_run=1, comparison_runs=[1])
        card = dict(row, replacement="        other += 1")
        evidence = dict(submission={"language": "python"}, blanks=[row],
                        runs=[{}, {"compared": [5]}])
        view = dict(evidence=evidence, cards=[card])
        self.assertEqual(list(confirmed_cards(view)), [card])
        evidence["submission"]["language"] = "c"
        self.assertEqual(list(confirmed_cards(view)), [])
        evidence["submission"]["language"] = "python"
        card["replacement"] = row["answer"] + " "
        self.assertEqual(list(confirmed_cards(view)), [])
