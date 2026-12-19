import unittest

from app.services.video_result import decode_video_result, ResultFormatError
from app.services.videos import _expand_video_updates, _video_slot_boundaries, _video_slot_check
from app.services.photo_cases import _list_filter_agg_cases
from app.services.python_sandbox import CaseSpec, PythonTest


class VideoRepairTests(unittest.TestCase):
    def test_context_recovery(self):
        for raw in ['{"1":"a" "2":"b"}', '{"1":"a","2":"b"]}']:
            text = '{"fill":{"contexts":' + raw + '}}'
            self.assertEqual(decode_video_result(text, video_fill=True)["fill"]["contexts"], {"1":"a","2":"b"})
            with self.assertRaises(ResultFormatError):
                decode_video_result(text)

    def test_no_guess_in_code_or_duplicate(self):
        for text in ['{"fill":{"answers":{"1":"a" "2":"b"}}}', '{"fill":{"contexts":{"1":"a" "1":"b"}}}']:
            with self.assertRaises(ResultFormatError):
                decode_video_result(text, video_fill=True)

    def test_statement(self):
        d = _video_slot_boundaries(dict(language="c", template=" if(a > b) { /*[3]*/",
            answers={"3":"if(a < b) {"}, references={"3":"a > b"}))
        self.assertEqual(d["template"], " /*[3]*/")
        self.assertEqual(d["references"]["3"], "if(a > b) {")

    def test_operator_scope(self):
        f = dict(language="c", template="n -= /*[1]*/;", answers={"1":"1"}, references={"1":"1"})
        fence = chr(96)*3
        reply = fence+"c\nint main(){\nn += 1;\n}\n"+fence
        d = _expand_video_updates(f, reply)
        self.assertEqual(d["answers"]["1"], "n -= 1")
        self.assertEqual(d["references"]["1"], "n += 1")
        self.assertEqual(_expand_video_updates(f, reply.replace("n += 1;", "n++;\nn--;")), f)

    def test_full_statement_observation(self):
        f = dict(language="c", template="n -= /*[1]*/;", answers={"1":"1"})
        self.assertFalse(_video_slot_check(f, [], {1:"n -= 1;"})[0].get("uncertain"))
        self.assertTrue(_video_slot_check(f, [], {1:"n += 1;"})[0]["uncertain"])

    def test_threshold(self):
        case = CaseSpec(name="混合", stdin="6 50 51 60 0 -3 -4", expected="大于50个数: 2\n3的倍数之和: 57")
        cases = _list_filter_agg_cases(PythonTest(cases=[case]), {"输入来源与字段":"整数",
            "计算与统计口径":"严格大于50的个数和3的倍数之和", "异常与边界规则":"50本身不计入，0是3的倍数"})
        self.assertTrue(cases[0].expected.endswith("108"))

    def test_dual_source_preserves_loop(self):
        d = _video_slot_boundaries(dict(language="c",
            template="for(i=0; i<n; i++) { // 填空题①",
            raw_source=["for(i=0; i<n; i++) {"],
            answers={"1":"i<=n"}, references={"1":"i<n"}))
        self.assertNotIn("raw_source", d)
        self.assertIn("for(i=0; /*[1]*/; i++)", d["template"])

    def test_different_raw_statement_not_discarded(self):
        d = _video_slot_boundaries(dict(language="c", template="if(/*[1]*/) {",
            raw_source="if(x<0) {", answers={"1":"x<0"}, references={"1":"x>0"}))
        self.assertEqual(d["raw_source"], "if(x<0) {")
