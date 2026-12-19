import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import Settings
from app.services.mistake_memory import collect_mistakes, list_mistakes, mistake_attempt
from app.services.mistake_stats import apply_history, category, history_prompt, mistake_stats


class MistakeMemoryTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.settings = Settings(_env_file=None, chat_database_path=Path(temp) / "chat.sqlite3",
                                 mistake_profile="test")
        self.path = self.settings.mistake_database_path
        self.row = dict(id=1, answer="1", classification="located", comparison_runs=[1], supporting_run=1)
        self.card = dict(id=1, line=1, classification="located", answer="1", replacement="2", ai_context="why")
        self.runs = [dict(status="mismatch"), dict(status="passed", changed=[1], compared=[1],
                                                  cases=[dict(expected="2")])]
        self.evidence = dict(source="print(1)", submission=dict(id="first", language="python"),
                             blanks=[self.row], runs=self.runs)
        self.view = dict(evidence=self.evidence, cards=[self.card], summary="", details="")
        self.enterContext(patch("app.services.python_result_window.card_result", return_value="result"))

    def record(self):
        collect_mistakes(self.settings, self.view, "print(___1___)")

    def test_video_only_rejects_provisional_and_broken_statement_boundaries(self):
        for source, provisional in (("print(1)", [2]), ("if x::\n    print(1)", []),
                                    ("    += 1", [])):
            self.view["provisional_ids"] = provisional
            self.evidence["source"] = source
            collect_mistakes(self.settings, self.view, "print(___1___)", video_id="clip")
            self.assertFalse(self.path.exists())
        self.evidence["source"] = "print(1)"
        collect_mistakes(self.settings, self.view, "print(___1___)", video_id="clip")
        self.assertTrue(self.path.exists())

    def test_partial_conflict_filters_slots_and_preserves_compile_evidence(self):
        self.evidence["expectation_conflicts"] = [{"index": 1}]
        self.runs[0].update(status="failed", syntax=True)
        self.runs[1].update(label="单空编译对照", status="mismatch")
        self.runs.append(dict(status="mismatch", compared=[2], label="单空替换"))
        self.runs.append(dict(status="mismatch", cases=[
            dict(status="passed", expected="2", expected_source="user"),
            dict(status="mismatch", expected="99", expected_source="model")]))
        self.evidence["blanks"].append(dict(self.row, id=2, supporting_run=2,
                                             comparison_runs=[2], recovered_cases=[1]))
        self.view["cards"].append(dict(self.card, id=2))
        self.evidence["sample_conflicts"] = [{"index": 0}]
        args = dict(request_id="mixed", reply="```python\nprint(2, 2)\n```")
        collect_mistakes(self.settings, self.view, "print(___1___, ___2___)", **args)
        self.assertFalse(self.path.exists())
        del self.evidence["sample_conflicts"]
        for _ in range(2):
            collect_mistakes(self.settings, self.view, "print(___1___, ___2___)", **args)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT slot FROM mistakes").fetchall(), [(1,)])

    def test_edit_categories(self):
        for old, new, expected in [
            ("i--;", "i++;", "direction"), ("++p", "--p", "direction"),
            ("x -= 1", "x += 1", "direction"), ("sum -= digit;", "sum += digit;", "update"),
            ("a[i] % 3 == 1", "a[i] % 3 == 0", "remainder"),
            ("if(x>=0)", "if(x>0)", "comparison"), ("p", "*p", "dereference"),
            ("n", "&n", "address"), ("a[i]", "a[i+1]", "index"),
            ("count++", "count++;", "semicolon"), ("1", "0", "other"),
            ('"i--"', '"i++"', "other"), ("x++", "y--", "other"),
        ]:
            with self.subTest(old=old):
                self.assertEqual(category(old, new, "c"), expected)
        self.assertEqual(category("n", "&n", "python"), "other")

    def test_stats_count_slots_attempts_and_distinct_questions(self):
        personal = self.settings.model_copy(update={"mistake_profile": "personal"})
        self.assertEqual(mistake_stats(self.settings)["items"], [])
        self.assertFalse(self.path.exists())
        self.evidence["submission"]["language"] = "c"
        self.evidence["source"] = "i--; j++;"
        self.row.update(answer="i--;")
        self.card.update(answer="i--;", replacement="i++;")
        self.evidence["blanks"].append(dict(self.row, id=2, answer="j++;"))
        self.view["cards"].append(dict(self.card, id=2, answer="j++;", replacement="j--;"))
        self.runs[1].update(changed=[1, 2], compared=[1, 2])
        for key in ("first", "first", "second", "third"):
            self.evidence["submission"]["id"] = key
            collect_mistakes(self.settings, self.view, "/*[1]*/ /*[2]*/",
                             video_id="B" if key == "third" else "A")
            if key == "second":
                self.assertFalse(mistake_stats(self.settings)["items"][0]["cross_question"])
                self.assertEqual(history_prompt(self.settings), "")
        stats = mistake_stats(self.settings)
        group, = stats["items"]
        for item in (stats, group):
            self.assertEqual((item["questions"], item["attempts"], item["occurrences"]), (2, 3, 6))
        self.assertTrue(group["cross_question"])
        self.assertEqual(group["category"], "direction")
        self.assertEqual([e["submission_id"] for e in group["examples"]], ["third", "second"])
        self.assertEqual([(r["submission_id"], r["slots"]) for r in group["recent"]],
                         [(k, [1, 2]) for k in ("third", "second", "first")])
        self.assertEqual(mistake_stats(personal)["items"], [])
        self.assertEqual(history_prompt(personal), "")
        prompt = history_prompt(self.settings)
        self.assertIn("递增与递减方向", prompt)
        self.assertNotIn("i--", prompt)
        self.assertNotIn("third", prompt)
        self.card.update(ai_context="已有说明", reminder="保留原有提醒。")
        self.evidence["blanks"][1]["classification"] = "candidate"
        apply_history(self.settings, self.view)
        self.assertIn("已收录 6 处", self.card["reminder"])
        self.assertIn("保留原有提醒", self.card["reminder"])
        self.assertEqual(self.card["ai_context"], "已有说明")
        self.assertNotIn("reminder", self.view["cards"][1])
        self.assertEqual(mistake_stats(self.settings), stats)
        self.evidence["submission"]["id"] = "fourth"
        collect_mistakes(self.settings, self.view, "/*[1]*/ /*[2]*/", video_id="B")
        refreshed = mistake_stats(self.settings)["items"][0]
        self.assertEqual(refreshed["attempts"], 4)
        self.assertEqual([r["submission_id"] for r in refreshed["recent"]], ["fourth", "third", "second"])
        self.assertFalse(personal.mistake_database_path.exists())

    def test_idempotent_attempt_repeat_and_separate_files(self):
        self.record()
        self.record()
        self.evidence["submission"]["id"] = "second"
        self.record()
        personal = self.settings.model_copy(update={"mistake_profile": "personal"})
        self.assertFalse(personal.mistake_database_path.exists())
        collect_mistakes(personal, self.view, "print(___1___)")
        for path, count in [(self.path, 2), (personal.mistake_database_path, 1)]:
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT occurrences FROM mistake_counts").fetchall(), [(count,)])
                saved = json.loads(db.execute("SELECT snapshot FROM attempts").fetchone()[0])
                self.assertEqual(saved["corrected"], "print(2)")

    def test_inconclusive_or_unverified_never_creates_library(self):
        for obj, fields in [(self.row, dict(classification="candidate")),
                            (self.card, dict(classification="unverified")),
                            (self.row, dict(attribution="combination")),
                            (self.view, dict(provisional_ids=[1])),
                            (self.row, dict(supporting_run=None)),
                            (self.runs[0], dict(status="passed")),
                            (self.runs[1], dict(status="limit")),
                            (self.runs[1], dict(cases=[dict(expected=None)]))]:
            with self.subTest(fields=fields), patch.dict(obj, fields):
                self.record()
                self.assertFalse(self.path.exists())

    def test_video_rejects_broken_transcription_and_groups_spacing(self):
        self.evidence["submission"]["language"] = "c"
        for source in ("if( __0__ )", "if ( if (x) )"):
            self.evidence["source"] = source
            collect_mistakes(self.settings, self.view, "if(/*[1]*/)", video_id="v")
            self.assertFalse(self.path.exists())
        self.evidence["source"] = "if(x>1)"
        with patch.dict(self.view, provisional_ids=[2]):
            collect_mistakes(self.settings, self.view, "if(/*[1]*/)", video_id="v")
            self.assertFalse(self.path.exists())
        for i, answer in enumerate(("x>1", "if(x > 1)")):
            self.evidence["submission"]["id"] = str(i)
            self.row["answer"] = answer
            self.card.update(answer=answer, replacement="x>2")
            collect_mistakes(self.settings, self.view, "if(/*[1]*/)", task_note=str(i), video_id="v")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT occurrences FROM mistake_counts").fetchall(), [(2,)])

        from app.services.mistake_memory import previous_video_reading
        self.assertEqual(previous_video_reading(self.settings, "v"), {1: "if(x > 1)"})
        self.assertEqual(previous_video_reading(self.settings, "other"), {})
        self.assertEqual(previous_video_reading(self.settings.model_copy(update={"mistake_profile":"personal"}), "v"), {})

    def test_library_groups_history_and_keeps_profiles_isolated(self):
        personal = self.settings.model_copy(update={"mistake_profile":"personal"})
        self.assertEqual(list_mistakes(self.settings), [])
        self.assertFalse(self.path.exists())
        self.record()
        self.evidence["submission"]["id"] = "second"
        self.row["answer"] = self.card["answer"] = "3"
        self.evidence["source"] = "print(3)"
        self.record()
        self.record()
        items = list_mistakes(self.settings)
        self.assertEqual(len(items), 1)
        self.assertEqual([a["id"] for a in items[0]["attempts"]], ["second", "first"])
        self.assertEqual(items[0]["cards"][0]["occurrences"], 2)
        self.assertEqual(items[0]["cards"][0]["answer"], "3")
        self.assertNotIn("evidence", items[0])
        self.assertEqual(mistake_attempt(self.settings, "first")["evidence"]["source"], "print(1)")
        self.assertEqual(mistake_attempt(self.settings, "second")["evidence"]["source"], "print(3)")
        self.assertIsNone(mistake_attempt(personal, "first"))
        self.assertEqual(list_mistakes(personal), [])
        self.assertFalse(personal.mistake_database_path.exists())
        self.evidence["submission"]["id"] = "third"
        collect_mistakes(self.settings, self.view, "print(___1___)", task_note="another task")
        self.assertEqual([q["title"] for q in list_mistakes(self.settings)], ["another task", ""])

    def test_same_exercise_across_template_photo_video_keeps_attempts(self):
        self.evidence["submission"]["language"] = "c"
        template = "int main(void) { int i=0; /*[1]*/ return i; }"
        self.evidence["source"] = template.replace("/*[1]*/", "i--;")
        for key, suffix in (("paste", ""), ("image", ";"), ("video", "")):
            self.evidence["submission"]["id"] = key
            self.row.update(answer="i--" if suffix else "i--;")
            self.card.update(answer=self.row["answer"], replacement="i++" if suffix else "i++;")
            collect_mistakes(self.settings, self.view, template.replace("*/", "*/" + suffix),
                             task_note=key, video_id="clip" if key == "video" else None)
        item, = list_mistakes(self.settings)
        self.assertEqual([a["id"] for a in item["attempts"]], ["video", "image", "paste"])
        stats = mistake_stats(self.settings)
        self.assertEqual((stats["questions"], stats["attempts"], stats["occurrences"]), (1, 3, 3))
        self.assertFalse(stats["items"][0]["cross_question"])
        self.assertEqual(history_prompt(self.settings), "")
        self.evidence["submission"]["id"] = "different"
        self.card["replacement"] = "i+=2;"
        collect_mistakes(self.settings, self.view, template, task_note="different")
        self.assertEqual(len(list_mistakes(self.settings)), 2)

    def test_c_video_fragment_and_whole_line_share_history_only_when_unambiguous(self):
        self.evidence["submission"]["language"] = "c"
        def record(key, line, answer, replacement):
            template = "int main(void) { int i=0;\n" + line + "\nreturn i; }"
            self.evidence["submission"]["id"] = key
            self.evidence["source"] = template.replace("/*[1]*/", answer)
            self.row.update(answer=answer)
            self.card.update(answer=answer, replacement=replacement)
            collect_mistakes(self.settings, self.view, template, video_id=key)

        record("whole", "/*[1]*/", "while(i>3) i++;", "while(i<3) i++;")
        record("part", "while(/*[1]*/) i++;", "i>3", "i<3")
        stats = mistake_stats(self.settings)
        self.assertEqual((stats["questions"], stats["attempts"], stats["occurrences"]), (1, 2, 2))
        self.assertEqual(len(list_mistakes(self.settings)[0]["attempts"]), 2)
        record("different", "/*[1]*/", "while(i>4) i++;", "while(i<4) i++;")
        self.assertEqual(len(list_mistakes(self.settings)), 2)
        record("operator", "while(i/*[1]*/3) i++;", ">", "<")
        self.assertEqual(len(list_mistakes(self.settings)), 4)

    def test_python_cross_entry_preserves_literals_and_slot_position(self):
        template = 'x = int(input())\nprint("answer", x + ___1___)\n'
        for key, code in (("paste", template), ("photo", template.replace("x + ", "x+")),
                          ("literal", template.replace("answer", "result")),
                          ("moved", template.replace("x + ___1___", "___1___ + x"))):
            self.evidence["submission"]["id"] = key
            self.evidence["source"] = code.replace("___1___", "1")
            collect_mistakes(self.settings, self.view, code, task_note=key)
        self.assertEqual([len(item["attempts"]) for item in list_mistakes(self.settings)], [1, 1, 2])
        self.assertEqual(mistake_stats(self.settings)["questions"], 3)

    def test_storage_error_does_not_break_delivery(self):
        self.path.mkdir()
        with self.assertLogs("app.services.mistake_memory", level="WARNING"):
            self.record()
