import unittest

from app.services.video_result import decode_video_result, ResultFormatError
from app.services.videos import _preserve_video_semicolons, _video_slot_check


class VideoSlotKeys(unittest.TestCase):
    def test_five_unquoted_context_keys_only_in_video_fill(self):
        text = '{"fill":{"contexts":{1:"a",2:"b",3:"c",4:"d",5:"e"},"answers":{"1":"x[1]"}}}'
        result = decode_video_result(text, video_fill=True)
        self.assertEqual(result["fill"]["contexts"], dict(zip("12345", "abcde")))
        self.assertEqual(result["fill"]["answers"], {"1": "x[1]"})
        with self.assertRaises(ResultFormatError):
            decode_video_result(text)

    def test_reject_duplicates_excess_and_unrelated_keys(self):
        for bad in ('{"fill":{"contexts":{1:"a","1":"b"}}}',
                    '{"fill":{"contexts":{1:"a",2:"b",3:"c",4:"d",5:"e",6:"f"}}}',
                    '{"fill":{"answers":{1:"a",2:"b",3:"c",4:"d"}}}',
                    '{"contexts":{1:"a"}}', '{"fill":{"contexts":{1:"a"'):
            with self.subTest(bad=bad), self.assertRaises(ResultFormatError):
                decode_video_result(bad, video_fill=True)


class VideoDelimiters(unittest.TestCase):
    def setUp(self):
        self.seen = set()
        self.fill = dict(language="c", template="    /*[3]*/", answers={"3":"temp = a[l]"},
                         references={"3":"temp = a[l]"})

    def render(self, template, **extra):
        return _preserve_video_semicolons({**self.fill, "template":template, **extra}, self.seen)["template"]

    def test_labelled_then_whole_slot(self):
        self.render("temp=a[l]; // 填空题③")
        self.assertEqual(self.render("    /*[3]*/ // 填空题③"), "    /*[3]*/; // 填空题③")
        self.assertEqual(self.render("/*[3]*/;"), "/*[3]*/;")
        self.assertEqual(self.render("/*[3]*/", answers={"3":"temp = a[r]"}), "/*[3]*/")
        self.assertEqual(self.render("/*[3]*/", uncertain=[3]), "/*[3]*/")
        self.assertEqual(self.render("/*[3]*/", language="python"), "/*[3]*/")
        self.assertEqual(self.render("if (/*[3]*/)"), "if (/*[3]*/)")
        self.assertEqual(self.render("/*[3]*/ // 填空题④"), "/*[3]*/ // 填空题④")

    def test_delimiter_must_be_observed(self):
        self.assertEqual(self.render("/*[3]*/"), "/*[3]*/")
        self.render("/*[3]*/;", uncertain=[3])
        self.assertEqual(self.render("/*[3]*/"), "/*[3]*/")
        self.render("/*[3]*/;")
        self.assertEqual(self.render("/*[3]*/"), "/*[3]*/;")
        self.assertEqual(self.render("/*[3]*/", references={"3":"temp = a[l];"}), "/*[3]*/")
        self.assertEqual(_preserve_video_semicolons(self.fill, set()), self.fill)

    def test_range_is_not_one_observation(self):
        fill = dict(language="c", template="/*[5]*/;", answers={"5":"r++"})
        quote = chr(96) + "l = 0;" + chr(96)
        for label, expected in [("空1至空5：", []), ("空5原答：", [5])]:
            checked, _ = _video_slot_check(fill, [{"frame_index":0,"description":label+quote}])
            self.assertEqual(checked.get("uncertain", []), expected)
