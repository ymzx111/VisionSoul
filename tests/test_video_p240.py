import json
import unittest

from app.services.photo_fill import parse_photo_fill
from app.services.videos import _video_raw_answers, _video_slot_check, _video_transcript


class VideoRawSourceTests(unittest.TestCase):
    def test_spliced_c_lines_and_disagreement(self):
        rows = ["int main() {", "    int n, i, tmp, even_cnt = 0, a[50];",
                "    for(i=0;i<n;i++) {", "        if (a[i] % 2 == 0) // 填空题①",
                "            even_cnt += a[i]; // 填空题②", "    }",
                "    for (i = 0; i < n / 2; i++) { // 填空题③", "        tmp = a[i];",
                "        a[i] = a[n - i]; // 填空题④", "        a[n - 1 - i] = tmp; // 填空题⑤",
                "    }", "    return 0;", "}"]
        refs = {"1":"if (a[i] % 2 == 0)", "2":"even_cnt++;",
                "3":"for (i = 0; i < n / 2; i++) {", "4":"a[i] = a[n - 1 - i];",
                "5":"a[n - 1 - i] = tmp;"}
        record = _video_raw_answers(dict(language="c", visible_ids=[1,2,3,4,5],
                                         raw_source=rows, references=refs))
        self.assertEqual(record["answers"]["2"], "even_cnt += a[i];")
        conflict, indices = _video_slot_check(record, [{"frame_index":3, "description":"空2原答：`even_cnt++;`"}])
        self.assertEqual(indices, {3})
        self.assertIn(2, conflict["uncertain"])
        draft = parse_photo_fill(json.dumps(_video_transcript(record, "5处填空", [])), video=True)
        self.assertFalse(draft.blocked)
        self.assertEqual({i for i in draft.answers if draft.answers[i] != draft.references[i]}, {2,4})

    def test_python_indent(self):
        record = _video_raw_answers(dict(language="python", visible_ids=[1,2],
            raw_source=["for x in xs: # 填空题①","    total -= x # 填空题②"],
            references={"1":"for x in xs:", "2":"    total += x"}))
        draft = parse_photo_fill(json.dumps(_video_transcript(record, "", [])), video=True)
        self.assertEqual(draft.template.replace("___2___", draft.answers[2]).splitlines()[1],
                         "    total -= x")

    def test_no_guess_from_references(self):
        record = dict(language="c", raw_source="int x = 0;", visible_ids=[1], references={"1":"x++;"})
        self.assertNotIn("answers", _video_raw_answers(record))
