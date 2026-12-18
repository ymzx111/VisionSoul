import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.videos import _video_transcript, _video_checklist
from app.services.source_files import TASK_CHECKLIST_FIELDS, validate_task_checklist
from app.services.photo_fill import parse_photo_fill
from app.services.video_result import decode_video_result, ResultFormatError


class VideoTranscriptTests(unittest.TestCase):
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
