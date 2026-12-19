import json
import unittest

from app.services.photo_cases import review_integer_cases
from app.services.python_sandbox import CaseSpec, PythonTest
from app.services.videos import _video_slot_boundaries, _unverified_video_reply
from app.services.photo_fill import extract_photo_fill


class VideoRegression(unittest.TestCase):
    def test_operator_scope(self):
        for answer, expected in [('a[j] < a[j+1]', '<'), ('a[0] < a[j+1]', 'a[0] < a[j+1]')]:
            f = _video_slot_boundaries(dict(language='c', template='if(a[j] /*[3]*/ a[j + 1]) {',
                                            answers={'3': answer}, references={'3': '>'}))
            self.assertEqual(f['answers']['3'], expected)

    def test_shared_label(self):
        line = 'l = /*[1]*/; r = /*[1]*/; // 填空题①'
        for var in ('r', 'x'):
            a = {'1': 'l = 0; ' + var + ' = n-1;'}
            f = _video_slot_boundaries(dict(language='c', template=line, answers=a, references=a))
            self.assertEqual(f['template'].count('/*[1]*/'), 1 if var == 'r' else 2)

    def test_missing_answer_same_template(self):
        def reply(answers):
            return '[图片填空]' + json.dumps(dict(language='python', template='___1___\n___2___',
                references={'1':'x = 2','2':'y = 2'}, answers=answers, uncertain=[])) + '\n' + chr(96)*3 + 'python\nx = 2\ny = 2\n' + chr(96)*3
        first = {'1':'x = 1','2':'y = 1'}
        text = _unverified_video_reply(reply(first), {1:'x = 1',2:'y = 1'}, reply({'1':'x = 1'}))
        self.assertEqual(extract_photo_fill(text)[1].answers, {1:'x = 1',2:'y = 1'})

    def test_verified_video_only(self):
        for raw, rule, expected, fixed in [
            ('3\n51 -3 50', '等于50不计入大于50的个数；0视作3的倍数', '大于50个数: 1\n3的倍数之和: -3', '大于50个数: 1\n3的倍数之和: 48'),
            ('0a9Z#ab09', '统计字母和数字字符，其余忽略', '字母个数: 3\n数字个数: 4', '字母个数: 4\n数字个数: 4'),
            ('3\n3 -2 0', '0 不计入正数或负数，也不计入正数之和；等于0忽略', '正数个数: 1\n负数个数: 1', '正数个数: 1\n负数个数: 1'),
        ]:
            anchor = {'输入来源与字段':'整数' if '\n' in raw else '字符串','计算与统计口径':rule}
            case = CaseSpec(name='样例', stdin=raw, expected=expected)
            fence = chr(96)*3
            reply = fence+'visionsoul-cases\n'+json.dumps([case.model_dump()])+'\n'+fence
            for video in (True, False):
                _, result = review_integer_cases(reply, PythonTest(cases=[case]), anchor, video=video)
                self.assertEqual(result.cases[0].expected, fixed if video else expected)
                self.assertEqual(result.cases[0].expected_source == 'local_verified', video)

    def test_for_predicate_duplicate(self):
        d = _video_slot_boundaries(dict(language="c", template="for(j=0; j < /*[2]*/; j++) {",
            answers={"2":"j < n - i"}, references={"2":"j < n - i - 1"}))
        self.assertEqual(d["template"], "for(j=0; /*[2]*/; j++) {")
