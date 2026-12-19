import json
import unittest

from app.services.videos import _video_slot_boundaries, _unverified_video_reply
from app.services.photo_fill import extract_photo_fill


class VideoBoundaries(unittest.TestCase):
    def test_pointer_assignment(self):
        d = _video_slot_boundaries(dict(language="c", template="    sum += /*[3]*/; // 填空题③",
            answers={"3":"sum += *p"}, references={"3":"*p"}))
        self.assertEqual(d["template"].replace("/*[3]*/", d["answers"]["3"]).strip(), "sum += *p; // 填空题③")
        self.assertEqual(d["references"]["3"], "sum += *p")

    def test_no_guess_on_missing_operator(self):
        d = _video_slot_boundaries(dict(language="c", template="x /*[4]*/;",
            answers={"4":"- 1"}, references={"4":"+= 1"}))
        self.assertIn("4", d["uncertain"])
        self.assertEqual(d["answers"]["4"], "- 1")

    def test_circled(self):
        self.assertEqual(_video_slot_boundaries({"references":{"①":"x"}})["references"], {"1":"x"})

    def test_only_agreed_slots_survive(self):
        def reply(value):
            return "[图片填空]" + json.dumps(dict(language="python", template="___1___\n___2___",
                answers={"1":"x = 1","2":value}, references={"1":"x = 2","2":"y = 2"}, uncertain=[])) + "\n```python\nx = 2\ny = 2\n```"
        kept = _unverified_video_reply(reply("y = 1"), {1:"x = 1",2:"y = 1"}, reply("y = 3"))
        _, draft, _ = extract_photo_fill(kept)
        self.assertEqual(draft.answers, {1:"x = 1"})
        self.assertEqual(draft.uncertain, {2})

    def test_label_with_matching_statement(self):
        d = _video_slot_boundaries(dict(language="c", template="    neg_cnt -= 1; // 填空题④",
            answers={"4": "`neg_cnt -= 1;`"}, references={"4": "neg_cnt += 1;"}))
        self.assertEqual(d["template"], "    /*[4]*/ // 填空题④")
        self.assertEqual(d["answers"]["4"], "neg_cnt -= 1;")

    def test_label_mismatch_does_not_delete_statement(self):
        line = "    neg_cnt -= 1; // 填空题④"
        d = _video_slot_boundaries(dict(language="c", template=line,
            answers={"4": "pos_cnt -= 1;"}, references={"4": "pos_cnt += 1;"}))
        self.assertEqual(d["template"], line)
