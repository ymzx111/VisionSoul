import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.videos import (_video_transcript, _video_checklist, _marked_python_refs,
                                 _split_fill_observations, Observation)
from app.services.source_files import TASK_CHECKLIST_FIELDS, validate_task_checklist
from app.services.photo_fill import parse_photo_fill
from app.services.video_result import decode_video_result, ResultFormatError


class VideoTranscriptTests(unittest.TestCase):
    def test_frame_alignment_requires_consistent_gutter_and_sibling(self):
        from unittest.mock import patch
        from app.services.video_indent import aligned_blocks
        lines = ["s=input()", "for c in s:", "    if c:", "        x+=1",
                 "    else:", "        y+=1", "print(x)"]
        rows = [(i*20, 24, x) for i, x in enumerate([40,40,70,100,70,70,40])]
        with patch("app.services.video_indent._row_starts", return_value=rows):
            self.assertEqual(aligned_blocks(lines, {5: "2"}, [1,2]), {5})
            self.assertFalse(aligned_blocks(lines, {5: "2"}, [1]))
            rows[5] = (100,24,100)
            self.assertFalse(aligned_blocks(lines, {5: "2"}, [1,2]))

    def test_adjacent_duplicate_update_requests_review(self):
        from app.services.videos import _suspect_video_slots
        from types import SimpleNamespace
        draft = SimpleNamespace(template="left++;\n    /*[1]*/;", language="c",
                                numbers={1}, answers={1:"left++"}, references={1:"right--"})
        self.assertIn(1, _suspect_video_slots(draft))
        draft.answers[1] = "right++"
        self.assertFalse(_suspect_video_slots(draft))

    def test_assignment_needs_independent_whole_line(self):
        from app.services.videos import _bind_scrolling_c_slots
        fill = dict(language="c", template="a=0; b=/*[1]*/;", answers={"1":"b=n"}, references={"1":"n"})
        obs = dict(description="空1原答：`b=n`（原行 `a=0; b=n;`）")
        aligned = _bind_scrolling_c_slots(fill, [obs])
        self.assertEqual(aligned["template"], "a=0; /*[1]*/;")
        self.assertEqual(aligned["references"], {"1":"b = n"})
        self.assertEqual(_bind_scrolling_c_slots(fill, [])["template"], fill["template"])

    def test_grouped_slots_keep_text_and_frame(self):
        row = dict(frame_index=3, keywords=["循环"], description="空1原答：x；" * 36)
        parts = [Observation.model_validate(x) for x in _split_fill_observations([row])]
        self.assertEqual("".join(p.description for p in parts), row["description"])
        self.assertTrue(all(p.frame_index == 3 for p in parts))

    def test_slot_key_missing_open_quote_only_in_video_fill(self):
        text = '{"fill":{"references":{4": "x % 3 == 0"}}}'
        self.assertEqual(decode_video_result(text, video_fill=True)["fill"]["references"]["4"], "x % 3 == 0")
        with self.assertRaises(ResultFormatError):
            decode_video_result(text)
        with self.assertRaises(ResultFormatError):
            decode_video_result('{"fill":{"answers":{"4":"a",4":"b"}}}', video_fill=True)

    def test_missing_refs_require_same_skeleton(self):
        raw = "n = 4\nfor i in range(n): # 填空题①\n    s -= i # 填空题②"
        fixed = raw.replace("range(n)", "range(n+1)").replace("-=", "+=")
        data = _video_transcript(dict(language="python", raw_source=raw), "", [],
                                 "[文件名: main.py]\n" + "```" + "python\n" + fixed + "\n" + "```")
        self.assertEqual(data["references"]["2"], "    s += i")
        self.assertEqual(data["raw_source"], raw)
        self.assertFalse(_marked_python_refs(raw, fixed.replace("②", "③")))
        self.assertFalse(_marked_python_refs(raw, fixed.replace("4", "5")))
        self.assertFalse(_marked_python_refs(raw, fixed.replace("②", "①")))

    def test_video_duplicate_checklist(self):
        fields = dict.fromkeys(TASK_CHECKLIST_FIELDS, "输入")
        fields.update(输入样例结构="题干：单行", 字段分隔符="空白", 输出格式要求="逆序整数，空格分隔")
        body = _video_checklist("code", fields)
        changed = dict(fields, 输出格式要求="逆序后的整数，空格分隔")
        self.assertEqual(validate_task_checklist(_video_checklist(body, changed, fill_delivery=True)), changed)
        with self.assertRaises(ValueError):
            _video_checklist(body, dict(fields, 输出格式要求="正序整数"), fill_delivery=True)

    def test_video_delimiter_synonyms(self):
        fields = dict.fromkeys(TASK_CHECKLIST_FIELDS, "输入")
        fields.update(输入来源与字段="一行字符串", 输入样例结构="题干：单行输入")
        for text, expected in (("空格", "空白"), ("不适用", "无")):
            result = _video_checklist("code", dict(fields, 字段分隔符=text))
            self.assertEqual(validate_task_checklist(result)["字段分隔符"], expected)

    def test_commentary_does_not_mark_identical_line_uncertain(self):
        data = _video_transcript(dict(language="python", raw_source=["if x:", "    y += 1 # 填空题①"],
            references={"1": "    y += 1"}, contexts={"1": "缩进正确"}), "", [],
            "[文件名: main.py]\n```python\nif x:\n    y += 1\n```")
        self.assertFalse(parse_photo_fill(json.dumps(data)).uncertain)

    def test_unquoted_slot_key_only_in_fill(self):
        payload = '{"fill":{"references":{2:"x += 1"}},"reply":"ok"}'
        self.assertEqual(decode_video_result(payload, video_fill=True)["fill"]["references"], {"2": "x += 1"})
        with self.assertRaises(ResultFormatError):
            decode_video_result(payload)
        for bad in ('{2:"x"}', '{"fill":{"answers":{"2":"x",2:"y"}}}', '{"fill":{"answers":{2:'):
            with self.assertRaises(ResultFormatError):
                decode_video_result(bad, video_fill=True)

    def test_raw_lines_keep_indentation_and_real_numbers(self):
        data = _video_transcript(dict(language="python", visible_ids=[1, 2],
            raw_source=["if n:", "    x = 1 # 填空题①", "else:", "x = 2 # 填空题②"],
            references={"1": "    x = 1", "2": "    x = 2"}), "", [])
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers[2], "x = 2")
        self.assertEqual(fill.references[2], "    x = 2")

    def test_only_reference_indent_tracks_unique_corrected_line(self):
        data = _video_transcript(dict(language="python", raw_source=[
            "for i in range(n): # 填空题①", "    total -= i # 填空题②"],
            references={"1": "    for i in range(n + 1):", "2": "        total += i"}),
            "", [], "[文件名: main.py]\n```python\nfor i in range(n + 1):\n    total += i # sum\n```")
        self.assertEqual(data["references"], {"1": "for i in range(n + 1):", "2": "    total += i"})
        self.assertIn("    total -= i", data["raw_source"])

    def parse(self, template, answers, refs, summary=""):
        data = _video_transcript(dict(language="python", template=template, answers=answers,
                                      references=refs), summary, [])
        return parse_photo_fill(json.dumps(data))

    def test_condition_assignment_and_fstring_keep_one_boundary(self):
        fill = self.parse(["if /*[1]*/: # 填空题①", "    count /*[2]*/ # 填空题②",
                           'print(f"计数: /*[3]*/") # 填空题③'],
                          {"1": "n > 0:", "2": "-= n", "3": "{n}"},
                          {"1": "n > 0", "2": "+= n", "3": "{count}"})
        self.assertEqual(fill.answers, {1: "if n > 0:", 2: "    count -= n", 3: 'print(f"计数: {n}")'})
        self.assertEqual(fill.references[2], "    count += n")

    def test_missing_lhs_is_not_inferred_from_correction(self):
        fill = self.parse("___1___\n___2___", {"1": "+= 1", "2": "x = 0"},
                          {"1": "count += 1", "2": "x = 1"})
        self.assertEqual(fill.uncertain, {1})
        self.assertEqual(fill.answers, {2: "x = 0"})

    def test_compressed_numbering_not_graded(self):
        fill = self.parse("a = ___1___\nb = ___2___", {"1": "1", "2": "2"},
                          {"1": "1", "2": "3"}, "程序有4处填空标号")
        self.assertFalse(fill.answers)
        self.assertEqual(fill.uncertain, {1, 2})
