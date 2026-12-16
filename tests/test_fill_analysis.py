import gc
from io import BytesIO
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import Settings, get_settings
from app.main import app
from app.services.code_reruns import source_snapshot
from app.services.deepseek import ModelReply
from app.services.fill_analysis import filled_source, site_blanks, template_blanks
from app.services.local_ide import viewer_started


TEMPLATE = """#include <stdio.h>
int main(void) {
    int a[5];
    int *p = /*[1]*/;
    for (int i = 0; i < 5; ++i) {
        if (scanf("%d", /*[2]*/) != 1) return 1;
    }
    for (int end = 4; end > 0; --end) {
        for (int i = 0; /*[3]*/; ++i) {
            if (/*[4]*/) {
                int tmp = *(p + i);
                *(p + i) = *(p + i + 1);
                *(p + i + 1) = tmp;
            }
        }
    }
    for (int i = 0; i < 5; ++i) {
        printf("%d%c", /*[5]*/, i == 4 ? '\\n' : ' ');
    }
    return 0;
}
"""
EXPECTED = {1: "a", 2: "p + i", 3: "i < end", 4: "*(p + i) < *(p + i + 1)", 5: "*(p + i)"}
ANSWERS = {**EXPECTED, 2: "p + / i", 3: "i < end - 1"}
REQUEST = {
    "language": "c", "template": TEMPLATE, "answers": ANSWERS, "references": EXPECTED,
    "cases": [
        {"name": "递增触及末项", "stdin": "1 2 3 4 5\n", "expected": "5 4 3 2 1\n"},
        {"name": "负数和重复值", "stdin": "-3 5 5 0 -1\n", "expected": "5 5 0 -1 -3\n"},
    ],
}


def analyze_sign_counts(settings):
    from app.services.fill_analysis import analyze_fill
    from app.services.photo_fill import extract_photo_fill
    from app.services.python_sandbox import PythonTest

    template = r"""#include <stdio.h>
int main(void) {
    int n, i, x, neg = 0, zero = 0, pos = 0;
    scanf("%d", &n);
    for (i = 0; /*[1]*/; ++i) {
        scanf("%d", /*[2]*/);
        if (/*[3]*/) ++neg;
        else if (x == 0) zero += /*[4]*/;
        else if (/*[5]*/) ++pos;
    }
    printf("%d %d %d\n", neg, zero, pos);
    return 0;
}
"""
    answers = {1: "i<n", 2: "&x", 3: "x<-1", 4: "2", 5: "x>1"}
    references = {**answers, 3: "x<0", 4: "1", 5: "x>0"}
    code = template
    for number, value in references.items():
        code = code.replace(f"/*[{number}]*/", value)
    data = dict(language="c", template=template, answers=answers, references=references, uncertain=[])
    _, fill, found = extract_photo_fill("[图片填空]" + json.dumps(data) + "\n[文件名: main.c]\n```c\n" + code + "```")
    assert found and fill and not fill.problem and not fill.uncertain
    assert fill.answers == answers and fill.references == references
    cases = [("neg", "1 -1", "1 0 0"), ("zero", "1 0", "0 1 0"), ("pos", "1 1", "0 0 1"),
             ("mix", "5 -2 -1 0 1 2", "2 1 2"), ("control", "2 -2 2", "1 0 1")]
    test = PythonTest(cases=[dict(name=k, stdin=x + "\n", expected=y + "\n") for k, x, y in cases])
    return analyze_fill(settings, fill.language, fill.template, fill.answers, fill.references, test,
                        "统计 n 个整数中负数、零、正数个数")


class FillAnalysisTests(unittest.TestCase):
    def test_circled_inventory_keeps_real_ids_and_repairs_witnessed_shift(self):
        from app.services.photo_fill import parse_photo_fill
        source = 'puts("// 填空题①");\nx++; // 填空题⑦\ny--; // 填空题⑪'
        data = dict(language="c", raw_source=source, visible_ids=["⑦", "⑪"])
        self.assertEqual(parse_photo_fill(json.dumps(data)).answers, {7:"x++;",11:"y--;"})
        data["visible_ids"] = [1,5]
        self.assertTrue(parse_photo_fill(json.dumps(data)).blocked)
        data["anchors"] = {"1":{"text":"x++; // 填空题①"}, "5":{"text":"y--; // 填空题⑤"}}
        fill = parse_photo_fill(json.dumps(data))
        self.assertFalse(fill.blocked)
        self.assertEqual(fill.answers, {1:"x++;",5:"y--;"})

    def test_average_cases_check_divisibility_and_expose_truncation(self):
        from app.services.photo_cases import _array_statistics_cases, PythonTest
        test = PythonTest(cases=[dict(stdin="3 6 7 8", expected="请输入3个整数：\n能被5整除的个数为：1\n总和为：21\n平均值为：7.00\n")])
        cases = _array_statistics_cases(test, {"计算与统计口径":"a[i] % 5 == 0，sum，avg"})
        self.assertIn("个数为：0", cases[0].expected)
        self.assertIn("平均值为：7.33", cases[1].expected)
        self.assertIsNone(_array_statistics_cases(test, {"计算与统计口径":"只统计正数"}))

    def test_raw_c_lines_own_answers_and_isolate_conflicts(self):
        from app.services.photo_fill import parse_photo_fill
        raw = 'avg = sum / n; // 填空题③\nprintf("%d", avg); // 填空题⑤'
        data = dict(language="c", version=2, raw_source=raw, visible_ids=[3,5],
                    answers={"5":"avg"}, references={"3":"avg = (float)sum / n;", "5":'printf("%.2f", avg);'})
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {3:"avg = sum / n;", 5:'printf("%d", avg);'})
        self.assertEqual(fill.template, "/*[3]*/\n/*[5]*/")
        data["anchors"] = {"5":{"text":'printf("%.2f", avg);'}}
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.uncertain, {5})
        self.assertEqual(fill.answers, {3:"avg = sum / n;"})
    def test_printf_format_preserves_numbered_student_line(self):
        from app.services.photo_fill import parse_photo_fill, _align_statements
        raw = r'printf("平均值为：%d\n", avg);'
        fixed = raw.replace("%d", "%.2f")
        for template, answer, ref in [(fixed.replace("avg", "/*[5]*/"), "avg", "avg"),
                                      (raw + " // 填空题⑤", raw, fixed),
                                      (raw.replace("avg", "/*[5]*/"), "avg", "avg")]:
            data = dict(language="c", template=template, answers={5:answer}, references={5:ref},
                        anchors={5:dict(text=raw)}, version=2, visible_ids=[5])
            fill = _align_statements(parse_photo_fill(json.dumps(data)), fixed)
            self.assertEqual(fill.answers, {5:raw})
            self.assertEqual(fill.references, {5:fixed})
            self.assertFalse(fill.uncertain)

    def test_partial_printf_format_on_numbered_line_uses_only_witnessed_variable(self):
        from app.services.photo_fill import parse_photo_fill
        data = dict(language="c", template=r'printf("偶数个数为：%d\n", evenCount); // 填空题③',
                    answers={"3":r'%d\n", evenCount'}, references={"3":"evenCount"})
        parsed = parse_photo_fill(json.dumps(data))
        self.assertEqual(parsed.answers, {3:"evenCount"})
        self.assertIn('/*[3]*/', parsed.template)
        data["answers"]["3"] = r'%d\n", wrongCount'
        with self.assertRaises(ValueError):
            parse_photo_fill(json.dumps(data))

    def test_end_label_pins_only_the_marked_branch(self):
        from app.services.photo_fill import parse_photo_fill
        source = 'puts("// /*[1]*/");\nif (up) {\n    floorNo--; // /*[1]*/\n} else {\n    floorNo--;\n}'
        data = dict(language="c", template=source, answers={"1":"floorNo--"}, references={"1":"floorNo++"})
        parsed = parse_photo_fill(json.dumps(data))
        self.assertEqual(parsed.template, source.replace("floorNo--; // /*[1]*/", "/*[1]*/;"))
        self.assertEqual(parsed.answers, {1:"floorNo--"})
        data.update(template="if (x > 0) /*[1]*/ // [1]", answers={"1":"positive--;"},
                    references={"1":"positive++;"}, version=2, visible_ids=[1],
                    anchors={"1":{"line":1,"text":"if (x > 0) positive--; // [1]"}})
        parsed = parse_photo_fill(json.dumps(data))
        self.assertEqual(parsed.answers, {1:"positive--;"})
        self.assertFalse(parsed.problem)

    def test_slot_context_is_optional_and_cannot_report_results(self):
        from app.services.photo_fill import PhotoFill, _slot_context
        source = "return n + fact(n-1);"
        card = dict(id=2, answer="+", replacement="*", line=1, classification="located")
        note = "每层要用 n 乘以下一层 fact 的返回值，加法会把连乘变成累加。"
        fill = PhotoFill("c", source, {2:"+"}, frozenset(), {2:"*"}, frozenset({2}), contexts={"2":note})
        self.assertEqual(_slot_context(fill, card, source), note)
        for bad in (None, [], "实测 fact 的实际输出为 99。", "这里的 count 是循环开始前的计数器。",
                    "你之前写 fact 时累计犯过 9 次错误。"):
            fill.contexts["2"] = bad
            self.assertEqual(_slot_context(fill, card, source), "")

    def test_scrolling_video_restores_only_observed_control_and_labelled_declaration(self):
        from app.services.videos import _align_video_conditions, _bind_scrolling_c_slots
        from app.services.photo_fill import parse_photo_fill

        data = dict(language="c", template="int max = a[0]; // 填空题2\n/*[4]*/\n    max=a[i];",
                    answers={"4":"a[i] < max"}, references={"2":"int max = a[0];", "4":"if(a[i]>max)"})
        obs = [dict(description="空4：`if (a[i] < max)` 后标 // 填空题4")]
        aligned = _align_video_conditions(_bind_scrolling_c_slots(data, obs))
        draft = parse_photo_fill(json.dumps(aligned))
        self.assertEqual(draft.answers, {2:"int max = a[0];", 4:"a[i] < max"})
        self.assertEqual(draft.references[4], "a[i]>max")
        self.assertIn("if (/*[4]*/)", draft.template)
        self.assertFalse(draft.uncertain)
        for observations in ([], [dict(description="空4：`if (a[i] > max)`")],
                             [dict(description=obs[0]["description"], uncertain=True)]):
            unconfirmed = _bind_scrolling_c_slots(data, observations)
            self.assertEqual(unconfirmed["uncertain"], [4])
            self.assertEqual(unconfirmed["template"], data["template"])

    def test_scrolling_video_uncertain_wrapper_requires_whole_source_match(self):
        from app.services.videos import _bind_scrolling_c_slots
        data = dict(language="c", template="int main(){\n/*[1]*/\n return 1;\nreturn 0;}",
                    answers={"1":"3<2"}, references={"1":"3>2"})
        obs = [dict(description="空1：`if(3<2)`", uncertain=True)]
        reply = "[文件名: main.c]\n```c\nint main(){if(3>2) return 1; return 0;}\n```"
        bound = _bind_scrolling_c_slots(data, obs, reply)
        self.assertIn("if (/*[1]*/)", bound["template"])
        self.assertEqual(bound["answers"], data["answers"])
        self.assertEqual(bound["uncertain"], [])
        self.assertEqual(_bind_scrolling_c_slots(data, obs, reply.replace("return 0", "return 2"))["uncertain"], [1])
        self.assertEqual(_bind_scrolling_c_slots(dict(data, uncertain=[1]), obs, reply)["uncertain"], [1])

    def test_scrolling_video_leaves_existing_wrappers_strings_and_doubts_alone(self):
        from app.services.videos import _bind_scrolling_c_slots
        template = 'puts("// 填空题1");\nint n=0; // 填空题2\nif (/*[3]*/) x++;'
        data = dict(language="c", template=template, answers={"3":"n<5"}, uncertain=[2])
        self.assertEqual(_bind_scrolling_c_slots(data, [dict(description="空3：`if (n<5)`")]), data)

    def test_video_trailing_markers_do_not_duplicate_expressions(self):
        from app.services.videos import _align_video_conditions
        data = dict(language="c", template="while(n > 0) { /*[1]*/\n digit = n % 10; /*[2]*/\n}",
                    answers={"1":"n>0","2":"n%10"})
        fixed = _align_video_conditions(data)
        self.assertEqual(fixed["template"], "while(/*[1]*/) {\n digit = /*[2]*/;\n}")
        other = dict(data, answers={"1":"n<0","2":"n+1"})
        self.assertEqual(_align_video_conditions(other), other)

    def test_video_unbound_label_keeps_corrected_test_without_false_mistakes(self):
        from app.services.photo_fill import PhotoFill, verify_photo_fill
        from app.services.videos import _suspect_video_slots
        from app.services.python_sandbox import PythonCheck, PythonTest
        template = 'puts("// 填空题8");\n/*[1]*/ // 填空题1\nx++; // 填空题2'
        fill = PhotoFill("c", template, {1:"x++;"}, frozenset(), {1:"x++;"}, frozenset({1}))
        self.assertEqual(_suspect_video_slots(fill), {2})
        with patch("app.services.photo_fill.analyze_fill") as analyze:
            check, review = verify_photo_fill(self.settings, fill, PythonTest(),
                lambda _: PythonCheck(status="passed", detail="ok"), "", video_reply="video")
        analyze.assert_not_called()
        self.assertEqual(check.status, "passed")
        self.assertIn("[2]", review[0][1])

    def test_all_entries_preserve_independent_line_probes(self):
        from app.services.fill_analysis import analyze_fill
        from app.services.python_sandbox import PythonCheck, PythonTest, CaseResult

        def result(actual):
            status = "passed" if actual == "8\n5\n" else "mismatch"
            case = CaseResult(name="pair", stdin="3 5", stdout=actual, expected="8\n5\n", status=status)
            return PythonCheck(status=status, detail=status, case_results=[case], phase="run")

        for first, second, verdict in [("8\n3\n", "-2\n5\n", "line"),
                                       ("8\n3\n", "8\n3\n", "combination"),
                                       ("8\n2\n", "-2\n5\n", "combination")]:
            for options in ({}, dict(photo_lines=True), dict(photo_lines=True, video_lines=True)):
                with patch("app.services.fill_analysis.run_c_sandbox",
                           side_effect=map(result, ("-2\n3\n", first, second, "8\n5\n"))):
                    analysis = analyze_fill(self.settings, "c", "int x=/*[1]*/, y=/*[2]*/;",
                        {1:"a-b", 2:"a<b?a:b"}, {1:"a+b", 2:"a>b?a:b"},
                        PythonTest(cases=[dict(name="pair", stdin="3 5", expected="8\n5\n")]), **options)
                self.assertEqual([r["attribution"] for r in analysis.report["blanks"]], [verdict]*2)
                if verdict == "line":
                    self.assertEqual([r["supporting_run"] for r in analysis.report["blanks"]], [1, 2])

    def test_video_limit_isolates_only_against_passing_reference(self):
        from app.services.photo_fill import PhotoFill, verify_photo_fill
        from app.services.fill_analysis import PythonCheck, PythonTest
        template = "int main(){ int i=0; while(i<3) { /*[1]*/; } return /*[2]*/; }"
        fill = PhotoFill("c", template, {1:"i--", 2:"0"}, frozenset(), {1:"i++", 2:"0"}, frozenset({1,2}))
        reply = "[文件名: main.c]\n```c\nint main(){ int i=0; while(i<3) { i++; } return 0; }\n```"
        limit = PythonCheck(status="limit", detail="达到资源上限")
        for status, expected in (("passed", "located"), ("mismatch", "unverified")):
            with patch("app.services.fill_analysis.run_c_sandbox", return_value=limit), \
                 patch("app.services.photo_fill.run_c_sandbox", return_value=limit):
                _, review = verify_photo_fill(self.settings, fill, PythonTest(),
                    lambda _: PythonCheck(status=status, detail=status), "", video_reply=reply)
            self.assertEqual(review.view["cards"][0]["classification"], expected)
            self.assertEqual(len(review.view["evidence"]["runs"]), 3)

    def test_video_limit_accepts_scanf_guard_only(self):
        from app.services.photo_fill import PhotoFill, _video_limit_probes
        from app.services.fill_analysis import PythonCheck, PythonTest
        template = 'int main(){int i; scanf("%d",&i); while(i<3){ /*[1]*/; }}'
        fill = PhotoFill("c", template, {1:"i--"}, frozenset(), {1:"i++"}, frozenset({1}))
        code = template.replace("/*[1]*/", "i++").replace('scanf("%d",&i);', 'if(scanf("%d",&i)!=1) return 1;')
        for limit, expected in (("3", {1:1}), ("4", {})):
            reply = "[文件名: main.c]\n```c\n" + code.replace("i<3", "i<"+limit) + "\n```"
            with patch("app.services.photo_fill.run_c_sandbox", return_value=PythonCheck(status="limit", detail="limit")):
                result = _video_limit_probes(self.settings, fill, PythonTest(), reply, dict(status="limit", runs=[{}]))
                self.assertEqual(result, expected)

    def test_video_size_guard_only_for_matching_inputs(self):
        from app.services.photo_fill import _video_reference_matches
        from app.services.fill_analysis import PythonTest
        original = 'int main(){int n;scanf("%d",&n);return 0;}'
        guarded = original.replace("return 0;", "if(n<=0 || n>20) return 1; return 0;")
        for size in (0, 8, 21):
            tests = PythonTest(cases=[dict(name="size", stdin=str(size), expected="")])
            self.assertEqual(_video_reference_matches(original, guarded, tests), size == 8)

    def test_photo_prompt_requires_discriminating_cases_and_verbatim_syntax(self):
        from app.services.photo_fill import IMAGE_FILL_TASK

        for phrase in ("visionsoul-cases 必须至少包含一组", "非对称区分用例", "大写数 != 小写数",
                       "a < b 与 a > b", "严禁在 answers 中补全漏写的分号", "原答必须保留 i++"):
            self.assertIn(phrase, IMAGE_FILL_TASK)

    def test_passed_review_lists_only_differing_supplied_references(self):
        from app.services.fill_presentation import compact_review
        from app.services.fill_analysis import analyze_fill, PythonCheck, PythonTest

        answers = {2: "1", 4: "2", 7: "3", 9: "4"}
        refs = {2: "1", 4: "1+1", 9: "2+2"}
        with patch("app.services.fill_analysis.run_python_sandbox",
                   return_value=PythonCheck(status="passed", detail="通过", stdout="10", exit_code=0)) as run:
            analysis = analyze_fill(self.settings, "python", "print(___2___+___4___+___7___+___9___)",
                                    answers, refs, PythonTest(expected="10"))
        run.assert_called_once()
        view = analysis.review.view
        self.assertIn("第 [4][9] 空原答与参考答案不同", view["summary"])
        self.assertNotIn("对照修正后用例通过", view["summary"])
        self.assertEqual(view["cards"], [])
        for references in ({}, answers, {2: "1"}):
            summary = compact_review(analysis.report, analysis.source, references)["summary"]
            self.assertNotIn("未能区分", summary)
            self.assertNotIn("对照修正后用例通过", summary)

    def test_reverse_divisible_min_prime_includes_prompts(self):
        from app.services.array_review import review_array_reply
        from app.services.python_sandbox import PythonTest, CaseSpec
        code = r'''int a[100]; printf("请输入n: "); printf("请输入%d个整数:\n",n);
printf("逆序:"); printf("%d ",a[i]); printf("\n");
printf("能被3整除:%d\n",count3); printf("最小:%d\n",min);
if(n%i) printf("%d是质数\n",n); else printf("%d不是质数\n",n);'''
        reply = "```c\n" + code + "\n```\n```visionsoul-cases\n[]\n```\n"
        test = PythonTest(cases=[CaseSpec(stdin="5\n1 2 3 4 6", expected="逆序:6 4 3 2 1")])
        _, checked = review_array_reply(reply, test, SimpleNamespace(language="c", template="// 判断n是否为质数\n"+code))
        self.assertEqual(checked.cases[0].expected, "请输入n: 请输入5个整数:\n逆序:6 4 3 2 1 \n能被3整除:2\n最小:1\n5是质数\n")
        self.assertTrue(checked.cases[1].expected.endswith("能被3整除:3\n最小:-6\n4不是质数\n"))

    def test_conflicting_array_rhs_only_marks_that_slot_uncertain(self):
        import json
        from app.services.photo_fill import parse_photo_fill
        data = dict(language="c", template="if(/*[1]*/) n++;\na[n-1-i]=a[i]; // 填空题2",
                    answers={"1": "i<1", "2": "temp"}, references={"1": "i>1", "2": "temp"})
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {1: "i<1"})
        self.assertEqual(fill.uncertain, {2})
        self.assertIn("a[n-1-i]=/*[2]*/;", fill.template)
        data["template"] = 'if(i<1) /*[1]*/\nn++;\na[n-1-i]=a[i]; /*[2]*/\nprintf("%d",n); /*[3]*/'
        data["answers"]["3"] = data["references"]["3"] = "n"
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {1: "i<1", 3: "n"})
        self.assertEqual(fill.uncertain, {2})
        self.assertIn("if(/*[1]*/)", fill.template)

    def test_recover_numbered_c_rows_without_inventing_empty_answers(self):
        from app.services.photo_fill import parse_photo_fill, _align_statements
        src = ('if(a[i] < max) // 填空题②\navg = sum / n; // 填空③\n'
               'printf("平均值: %.2f\\n", avg); // 填空题④\n/*[5]*/ // 填空题⑤')
        fill = parse_photo_fill(json.dumps(dict(language="c", template=src, answers={},
            references={"2":"if(a[i] > max)", "3":"avg = sum / n;"})))
        self.assertEqual(fill.answers[2], "a[i] < max")
        self.assertEqual(fill.references[2], "a[i] > max")
        self.assertEqual(fill.answers[3], "avg = sum / n;")
        self.assertEqual(fill.missing, {5})
        self.assertEqual(_align_statements(fill, "avg = sum / (float)n;").references[3], "avg = sum / (float)n;")
        shifted = dict(language="c", template="avg = sum / n;", answers={"3":"sum / n"},
                       anchors={"3":{"line":38, "text":"avg = sum / n; // 填空题③"}})
        self.assertEqual(parse_photo_fill(json.dumps(shifted)).answers, {3:"sum / n"})
        self.assertEqual(parse_photo_fill(json.dumps(shifted)[:-1]+",}").answers, {3:"sum / n"})

    def test_numbered_printf_partial_format_requires_same_anchor_and_reference(self):
        from app.services.photo_fill import parse_photo_fill
        line = r'printf("数量：%d\n", count);'
        src = line + " // 填空题③\nif(n%2=0) // 填空题④"
        for fragment in ("%d", r'数量：%d\n", count'):
            data = dict(language="c", template=src, anchors={"3":{"text":line}},
                        answers={"3":fragment,"4":"n%2=0"}, references={"3":fragment,"4":"n%2==0"})
            fill = parse_photo_fill(json.dumps(data))
            self.assertEqual(fill.answers, {3:line, 4:"n%2=0"})
            data["anchors"]["3"]["text"] = line.replace("count", "other")
            with self.assertRaises(ValueError):
                parse_photo_fill(json.dumps(data))

    def test_paired_output_slots_and_optional_input_guard(self):
        from app.services.photo_fill import parse_photo_fill, _align_statements
        src = '/*[1]*/\nprintf("平均值: %.2f\\n", sum / 10); // 填空题③ 和 填空题④'
        scan = 'scanf("%d", &a[i]);'
        fill = parse_photo_fill(json.dumps(dict(language="c", template=src, answers={"1":scan},
            references={"1":'if(scanf("%d", &a[i]) != 1) return 0;'})))
        self.assertEqual(fill.answers, {1:scan, 3:r'"平均值: %.2f\n"', 4:"sum / 10"})
        supplied = parse_photo_fill(json.dumps(dict(language="c", template=src, answers=fill.answers)))
        self.assertEqual(supplied.answers, fill.answers)
        self.assertEqual(_align_statements(fill, "").references[1], scan)
        anchor = {"text":src.splitlines()[1]}
        paired = parse_photo_fill(json.dumps(dict(language="c", version=2, visible_ids=[3,4],
            template='printf(/*[3]*/, ); /*[4]*/', answers={}, anchors={"3":anchor,"4":anchor})))
        self.assertEqual(paired.answers, {3:r'"平均值: %.2f\n"', 4:"sum / 10"})
        self.assertFalse(paired.uncertain)

    def test_shifted_id_requires_matching_original_line(self):
        from app.services.photo_fill import parse_photo_fill
        src = 'printf("计数%d", count); // 填空题③\nif(/*[3]*/) // 填空题④'
        data = dict(language="c", version=2, template=src, visible_ids=[3],
                    answers={"3":"n%2=0"}, references={"3":"n%2==0"},
                    anchors={"3":{"text":"if(n%2=0) // 填空题④"}})
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {3:'printf("计数%d", count);', 4:"n%2=0"})
        self.assertEqual(fill.references[4], "n%2==0")
        self.assertFalse(fill.problem)
        data["anchors"]["3"]["text"] = "if(n%2=0) // 填空题③"
        self.assertNotIn(4, parse_photo_fill(json.dumps(data)).answers)

    def test_threshold_count_missing_cases_uses_original_labels_and_maximum(self):
        from app.services.array_review import review_count_max
        from app.services.local_ide import split_model_cases
        from app.services.photo_fill import parse_photo_fill
        code = r'''int main(){int n,i,a[50],sum=0,max,count=0;
printf("输入n");scanf("%d",&n);printf("输入%d个整数",n);
for(i=0;i<n;i++)scanf("%d",&a[i]);
max=a[0];for(i=0;i<n;i++){if(a[i]>10)count++;sum+=a[i];if(a[i]<max) // 填空题②
max=a[i];}
printf("大于10的个数%d\n",count);printf("总和%d\n",sum);printf("最大值%d\n",max);
if(n%2==0)printf("%d是偶数",n);else printf("%d是奇数",n);}'''
        fill = parse_photo_fill(json.dumps(dict(language="c",template=code.replace("a[i]<max","/*[2]*/"),
                                                answers={"2":"a[i]<max"})))
        fence = chr(96)*3
        raw = fence+"c\n"+code+"\n"+fence+"\n"
        checked = review_count_max(raw, fill)
        self.assertIn("a[i]>max", checked)
        self.assertIn("最大值18", split_model_cases(checked)[1].cases[0].expected)
        self.assertEqual(fill.answers[2], "a[i]<max")
        other = raw.replace("最大值","最小值")
        self.assertIn("最大值18", split_model_cases(review_count_max(other, fill))[1].cases[0].expected)
        genuine_min = parse_photo_fill(json.dumps(dict(language="c",template=fill.template.replace("最大值","最小值"),
                                                      answers={"2":"a[i]<max"})))
        self.assertEqual(review_count_max(other, genuine_min), other)

    def test_negative_mean_includes_input_prompts(self):
        from app.services.array_review import review_array_reply
        from app.services.python_sandbox import CaseSpec, PythonTest
        code = r'''int a[50],sum=0; float avg;
printf("输入n");printf("输入%d个整数\n",n);
if(a[i]<0)negCount++;sum+=a[i];avg=(float)sum/n;
printf("负数%d\n",negCount);printf("总和%d\n",sum);printf("平均%.2f\n",avg);'''
        fence = chr(96)*3
        raw = fence + "c\n" + code + "\n" + fence + "\n" + fence + "visionsoul-cases\n[]\n" + fence
        test = PythonTest(cases=[CaseSpec(stdin="3\n1 2 4", expected="平均2.33")])
        _, checked = review_array_reply(raw, test, None)
        self.assertEqual(checked.cases[0].expected, "输入n输入3个整数\n负数0\n总和7\n平均2.33\n")

    def test_ten_integer_expected_is_independent_of_original_loop(self):
        from app.services.array_review import review_array_reply
        from app.services.python_sandbox import CaseSpec, PythonTest
        from test_code_delivery import checklist
        code = r'''int main(){int a[10],max,min,i,sum=0;
printf("输入");for(i=0;i<10;i++)scanf("%d",&a[i]);
max=a[0];min=a[0];for(i=1;i<10;i++){if(a[i]>max)max=a[i];if(a[i]<min)min=a[i];sum+=a[i];}
printf("最大%d\n",max);printf("最小%d\n",min);printf("平均%.2f\n",sum/10.0);
if(max>min)printf("大于");else printf("不大于");}'''
        fence = chr(96)*3
        raw = checklist(inputs="标准输入 10 个整数") + fence + "c\n" + code + "\n" + fence + "\n" + fence + "visionsoul-cases\n[]\n" + fence
        test = PythonTest(cases=[CaseSpec(stdin="1 2 3 4 5 6 7 8 9 10", expected="4.95")])
        fixed, checked = review_array_reply(raw, test, None)
        self.assertIn("首项也参与求和", fixed)
        self.assertIn("平均5.50", checked.cases[0].expected)
        self.assertEqual(test.cases[0].expected, "4.95")

    def test_declared_quoted_slot_with_duplicate_end_label(self):
        import json
        from app.services.photo_fill import parse_photo_fill
        data = dict(language="c", template='printf("/*[3]*/", evenCount); // 填空题3',
                    answers={"3": "偶数个数：%d"}, references={"3": "偶数个数：%d"})
        fill = parse_photo_fill(json.dumps(data))
        self.assertIn('printf(/*[3]*/, evenCount);', fill.template)
        self.assertEqual(fill.answers[3], '"偶数个数：%d"')
        self.assertEqual(parse_photo_fill(json.dumps(data)[:-1]).answers, fill.answers)
        with self.assertRaises(ValueError):
            parse_photo_fill(json.dumps(data)[:-3])

    def test_reverse_fallback_checks_whole_contract_and_keeps_inputs(self):
        from app.services.array_review import recover_reverse_delivery
        from app.services.local_ide import split_model_cases
        from app.services.source_files import parse_generated_code_or_infer
        from test_code_delivery import checklist
        code = r'''#include <stdio.h>
int main(){
  int a[100],n,i,temp,evenCount=0;
  printf("请输入个数: "); scanf("%d",&n); printf("输入%d个数\n",n);
  for(i=0;i<n;i++){scanf("%d",&a[i]); if(a[i]%2==1) evenCount++;}
  for(i=0;i<n;i++){temp=a[i];a[i]=a[n-1-i];a[n-1-i]=a[i];}
  printf("逆序: ");for(i=0;i<n;i++)printf("%d ",a[i]);printf("\n");
  printf("偶数: %d\n",evenCount);int max=a[0];
  for(i=1;i<n;i++)if(a[i]<max)max=a[i];
  printf("最大: %d\n",max);
  if(n%2==1)printf("%d是偶数\n",n);else printf("%d是奇数\n",n);
}'''
        head = checklist(inputs="标准输入 n 和 n 个整数", calculation="统计偶数、逆序、求最大值、判断奇偶")
        fence = chr(96)*3
        raw = head + "[文件名: main.c]\n" + fence + "c\n" + code + "\n" + fence + "\n"
        fixed = recover_reverse_delivery(raw)
        self.assertEqual(len(split_model_cases(fixed)[1].cases), 2)
        self.assertIn("n / 2", parse_generated_code_or_infer(fixed)[1])
        split = checklist(inputs="标准输入 n 和 n 个整数", calculation="统计偶数、逆序、求最大值", output="输出n奇偶")
        self.assertIn("n / 2", recover_reverse_delivery(raw.replace(head, split)))
        other = raw.replace("最大", "最小")
        self.assertEqual(recover_reverse_delivery(other), other)
        given = raw + fence + 'visionsoul-cases\n[{"stdin":"3 1 2 4","expected":"wrong"}]\n' + fence
        result = split_model_cases(recover_reverse_delivery(given))[1].cases[0]
        self.assertEqual(result.stdin, "3 1 2 4")
        self.assertIn("逆序: 4 2 1", result.expected)

    def test_reverse_expected_is_independent_of_wrong_model_and_swap(self):
        from app.services.array_review import review_array_reply
        from app.services.python_sandbox import PythonTest, CaseSpec
        code = r'''printf("请输入n：");
printf("请输入%d个整数：\n",n);
for(i=0;i<n;i++){temp=a[i];a[i]=a[n-1-i];a[n-1-i]=temp;}
printf("逆序后的数组为：");
for(i=0;i<n;i++) printf("%d ",a[i]);
printf("\n");
printf("偶数个数为：%d\n",evenCount);
printf("最大值为：%d\n",max);
if(n%2==0) printf("%d是偶数\n",n); else printf("%d是奇数\n",n);'''
        reply = "```c\n" + code + "\n```\n```visionsoul-cases\n[]\n```\n"
        test = PythonTest(cases=[CaseSpec(stdin="5\n3 8 1 6 2", expected="6是偶数"),
                                 CaseSpec(stdin="2\n-2 -4", expected="wrong")])
        new, checked = review_array_reply(reply, test, SimpleNamespace(language="c", template=code))
        self.assertEqual(new.count("n / 2"), 1)
        self.assertIn("for(i=0;i<n;i++) printf", new)
        self.assertEqual(checked.cases[0].expected, "请输入n：请输入5个整数：\n逆序后的数组为：2 6 1 8 3 \n偶数个数为：3\n最大值为：8\n5是奇数\n")
        self.assertTrue(checked.cases[1].expected.endswith("偶数个数为：2\n最大值为：-2\n2是偶数\n"))
        self.assertEqual(test.cases[0].expected, "6是偶数")

    def test_photo_preserves_original_condition_and_mirror_assignment(self):
        from app.services.photo_fill import parse_photo_fill
        data = dict(language="c", version=2, visible_ids=[1, 2, 4],
                    template="if(/*[1]*/)\na[n-1-i] = /*[2]*/;\nif(a[i] > max) /*[4]*/",
                    anchors={1:{"text":"if(a[i]%2==1)"}, 2:{"text":"a[n-1-i] = a[i];"},
                             4:{"text":"if(a[i] < max)"}},
                    answers={1:"a[i]%2==0", 2:"temp", 4:"a[i] > max"})
        data["references"] = data["answers"]
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {1:"a[i]%2==1", 2:"a[i]", 4:"a[i] < max"})
        self.assertEqual(fill.references, data["references"])
        data["uncertain"] = [4]
        self.assertNotIn(4, parse_photo_fill(json.dumps(data)).answers)

    def test_photo_mixed_markers_and_missing_printf_quotes(self):
        from app.services.photo_fill import parse_photo_fill
        data = dict(language="c", template=r'''if(/*[1]*/) // 填空题1
 a[i]=temp; // 填空题2
 printf("偶数个数为: %d\n", evenCount); // 填空题3''',
                    answers={1:"i<n", 2:"temp", 3:r"偶数个数为: %d\n, evenCount"})
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.answers, {1:"i<n", 2:"temp", 3:"evenCount"})
        self.assertIn('printf("偶数个数为: %d\\n", /*[3]*/);', fill.template)

    def test_photo_retry_preserves_five_ids_when_four_anchors_shift(self):
        from app.services.photo_fill import extract_photo_fill
        lines = ["if(a[i]%2==1)", "a[n-1-i] = temp;", 'printf("%d",evenCount);',
                 "if(a[i] > max)", "if(n%2==1)"]
        def marked(rows):
            return {i: {"text": f"{line} // 填空题{i}"} for i,line in enumerate(rows, 1)}
        def reply(data):
            return "[图片填空]" + json.dumps(data) + "\n"
        anchors = marked(lines)
        answers = {1:"a[i]%2==1",2:"a[n-1-i] = temp",3:"evenCount",4:"a[i] > max",5:"n%2==1"}
        first = dict(language="c", version=2, visible_ids=list(answers), anchors=anchors, answers=answers,
                     references={**answers,1:"a[i]%2==0",5:"n%2==0"},
                     template="\n".join(a["text"] for a in anchors.values()).replace("n%2==1","n%2==0"))
        _, base, _ = extract_photo_fill(reply(first) + "[文件名: a.c]\n```c\nint main(){return 0;}\n```")
        self.assertEqual(base.answers, answers)
        shifted = [lines[0], "a[n-1-i] = a[i];", "if(a[i] < max)", lines[4]]
        retry = dict(language="c", anchors=marked(shifted), answers={2:"a[i]",3:"max=a[i]",4:lines[4]},
                     template="\n".join(shifted).replace("= a[i];","= /*[2]*/;"))
        _, recovered, _ = extract_photo_fill(reply(retry), previous=base)
        self.assertEqual(recovered.answers, {**answers,2:"a[n-1-i] = a[i]",4:"a[i] < max"})
        retry["uncertain"] = [2]
        self.assertEqual(extract_photo_fill(reply(retry), previous=base)[1].answers, answers)

    def test_photo_rejects_extra_loop_and_deduplicates_output(self):
        from app.services.photo_fill import parse_photo_fill
        template = 'a[j] = /*[2]*/;\nprintf("%d", x); /*[3]*/'
        data = dict(language="c", template=template, answers={2:"a[i]", 3:'printf("%d",x);'},
                    references={2:"for(i=0;i<n/2;i++){a[j]=temp;}", 3:'printf("%d",x);'})
        fill = parse_photo_fill(json.dumps(data))
        self.assertNotIn(2, fill.references)
        code, _ = filled_source(fill.template, template_blanks(fill.template, "c"), fill.answers)
        self.assertEqual(code.count("printf"), 1)

    def test_photo_separate_outputs_and_external_loop_error(self):
        from app.services.photo_fill import parse_photo_fill, verify_photo_fill
        from app.services.c_sandbox import run_c_sandbox
        from app.services.python_sandbox import PythonTest, CaseSpec
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASI compiler unavailable")
        original = r"""#include <stdio.h>
int main(){
int n,i,temp,a[100],evenCount=0;
scanf("%d",&n);
for(i=0;i<n;i++) scanf("%d",&a[i]);
for(i=0;i<n;i++){
 if(a[i]%2==1) // 填空题1
    evenCount++;
}
for(i=0;i<n;i++){
 temp=a[i];
 a[i]=a[n-1-i];
 a[n-1-i]=a[i]; // 填空题2
}
for(i=0;i<n;i++) printf("%d ",a[i]);
puts("");
printf("even=%d\n",evenCount); // 填空题3
int max=a[0];
for(i=1;i<n;i++){
 if(a[i]<max) // 填空题4
    max=a[i];
}
printf("max=%d\n",max);
if(n%2==1) // 填空题5
 puts("even");
else puts("odd");
return 0;
}"""
        answers = {1:"a[i]%2==1", 2:"a[i]", 3:r'printf("even=%d\n",evenCount);', 4:"a[i]<max", 5:"n%2==1"}
        refs = {**answers, 1:"a[i]%2==0", 2:"temp", 4:"a[i]>max", 5:"n%2==0"}
        fill = parse_photo_fill(json.dumps(dict(language="c", template=original, answers=answers,
            version=2, visible_ids=list(answers), anchors={3:{"text":answers[3]}}, references=refs)))
        self.assertEqual(fill.answers, answers)
        code, _ = filled_source(fill.template, template_blanks(fill.template, "c"), refs)
        code = code.replace("i<n;i++){\n temp", "i<n/2;i++){\n temp")
        test = PythonTest(cases=[CaseSpec(name="mixed", stdin="5\n5 3 9 4 2", expected="2 4 9 3 5 \neven=2\nmax=9\nodd\n")])
        check, review = verify_photo_fill(self.settings, fill, test,
            lambda t: run_c_sandbox(self.settings, code, "c", t), "")
        self.assertEqual(check.status, "passed")
        cards = review.view["cards"]
        self.assertEqual([c["id"] for c in cards if c["classification"] == "located"], [1,4,5])
        self.assertEqual([c["id"] for c in cards], [1,2,4,5])
        self.assertIn("temp", cards[1]["reason"])
        self.assertEqual(len(review.view["evidence"]["runs"]), 5)

    def test_photo_anchor_variants_preserve_only_confirmed_answers(self):
        from app.services.photo_fill import parse_photo_fill

        answers = {1: "lower++;", 2: "digit++;", 3: "other++;", 4: "i++;"}
        template = "if (a) lower++;\nelse if (b) digit++;\nelse other++;\ni++;\n"
        labels = "".join(f"{s} // 填空题{i}\n" for i, s in enumerate(template.splitlines(), 1))
        data = dict(language="c", version=2, visible_ids=list(answers), answers=answers, references=answers,
                    anchors={"1": {"text": "if(a) /* 填空题① */;"},
                             "2": {"text": "else if ( b ) _____; // 填空题②"},
                             "3": {"line": 3, "text": "___3___;"},
                             "4": {"text": " i ++ ; // 空4"}})
        for source in (template, labels):
            with self.subTest(source=source):
                fill = parse_photo_fill(json.dumps(dict(data, template=source)))
                self.assertEqual(fill.answers, answers)
                self.assertFalse(fill.uncertain)
        data["anchors"]["1"]["text"] = "if (!a) /*[1]*/;"
        data["anchors"]["2"]["text"] = "else if (b) /*[3]*/;"
        fill = parse_photo_fill(json.dumps(dict(data, template=labels, uncertain=[4])))
        self.assertEqual(fill.uncertain, {1, 2, 4})
        self.assertEqual(fill.answers, {3: "other++;"})

    def test_partial_photo_four_sections_for_confirmed_error(self):
        self._check_upper_lower_photo(partial=True)

    def test_photo_upper_lower_symmetry_warning_and_asymmetric_detection(self):
        self._check_upper_lower_photo(partial=False)

    def _check_upper_lower_photo(self, *, partial):
        from app.services.c_sandbox import run_c_sandbox
        from app.services.photo_fill import PhotoFill, verify_photo_fill
        from app.services.python_sandbox import PythonTest

        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        template = r"""#include <stdio.h>
int main(void) {
    char s[64];
    int i=0, upper=0, lower=0, digit=0, other=0;
    if (!fgets(s, sizeof(s), stdin)) return 1;
    while (s[i] && s[i]!='\n') {
        if (s[i]>='A' && s[i]<='Z') upper++;
        else if (s[i]>='a' && s[i]<='z') /*[1]*/
        else if (s[i]>='0' && s[i]<='9') /*[2]*/
        else /*[3]*/
        /*[4]*/
    }
    printf("upper=%d\n", upper);
    /*[5]*/
    return 0;
}"""
        answers = {1: "lower++;", 2: "digit++;", 3: "other++;", 4: "i++;", 5: r'printf("lower=%d\n", upper);'}
        refs = {**answers, 5: r'printf("lower=%d\n", lower);'}
        fill = PhotoFill("c", template, answers, frozenset(), refs, frozenset(answers))
        code, _ = filled_source(template, template_blanks(template, "c"), refs)
        if partial:
            from app.services.photo_fill import extract_photo_fill
            data = dict(language="c", template=template, answers=answers, references=refs,
                        uncertain=[1, 2, 3, 4])
            reply = "[图片填空]" + json.dumps(data) + "\n[文件名: main.c]\n```c\n" + code + "\n```"
            _, fill, _ = extract_photo_fill(reply)
            self.assertIsNone(fill.problem)
            self.assertEqual(fill.answers, {5: answers[5]})
            test = PythonTest(cases=[dict(name="区分大小写", stdin="Ab3!c\n", expected="upper=1\nlower=2\n")])
            with patch("app.services.photo_fill.run_c_sandbox", wraps=run_c_sandbox) as first, \
                 patch("app.services.fill_analysis.run_c_sandbox", wraps=run_c_sandbox) as probes:
                check, review = verify_photo_fill(self.settings, fill, test,
                    lambda t: run_c_sandbox(self.settings, code, "c", t), "统计大小写字母")
            self.assertEqual(check.status, "passed")
            first.assert_called_once()
            probes.assert_called_once()
            self.assertEqual([title for title, _ in review], ["一、错误定位与实测证据", "二、上下端代码联系分析",
                                                           "三、核心错误点定性", "四、更正思路与修改建议"])
            self.assertTrue(review[0][1].startswith("第 [1]、[2]、[3]、[4] 空暂用参考补齐"))
            self.assertIn("已定位 [5]", review[0][1])
            self.assertIn("Ab3!c", review[1][1])
            self.assertIn("输出变量选错", review[2][1])
            self.assertIn(refs[5], review[3][1])
            self.assertEqual(review.view["provisional_ids"], [1, 2, 3, 4])
            self.assertEqual(review.view["passed"], [])
            self.assertNotIn("lower++;", review.view["summary"])
            self.assertEqual([(c["id"], c["attribution"]) for c in review.view["cards"]], [(5, "single")])
            runs = review.view["evidence"]["runs"]
            self.assertEqual([r["status"] for r in runs], ["mismatch", "passed", "passed"])
            self.assertEqual(runs[0]["cases"][0]["actual"].strip(), "upper=1\nlower=1")
            self.assertEqual(runs[1]["changed"], [5])
            return
        equal = dict(name="equal", stdin="Ab1!\n", expected="upper=1\nlower=1\n")
        unequal = dict(name="unequal", stdin="Abb1!\n", expected="upper=1\nlower=2\n")

        def review_for(cases):
            check, review = verify_photo_fill(self.settings, fill, PythonTest(cases=cases),
                lambda test: run_c_sandbox(self.settings, code, "c", test), "统计大小写字母")
            self.assertEqual(check.status, "passed")
            return review.view

        symmetric = review_for([equal])
        self.assertEqual([r["status"] for r in symmetric["evidence"]["runs"]], ["passed", "passed"])
        self.assertEqual(symmetric["cards"], [])
        self.assertIn("第 [5] 空原答与参考答案不同，但本轮用例未能区分输出差异（可能用例过于对称），建议补充区分性用例复验。",
                      symmetric["summary"])
        self.assertIn("[5] " + answers[5], symmetric["summary"])
        distinct = review_for([equal, unequal])
        self.assertEqual([r["status"] for r in distinct["evidence"]["runs"]], ["mismatch", "passed", "passed"])
        self.assertNotIn("未能区分", distinct["summary"])
        self.assertEqual([(c["id"], c["attribution"]) for c in distinct["cards"]], [(5, "single")])

    def test_sign_counts_explain_single_recoveries_and_joint_pass(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        analysis = analyze_sign_counts(self.settings)
        runs = analysis.report["runs"]
        self.assertEqual([run["changed"] for run in runs], [[], [3, 4, 5], [4, 5], [3, 5], [3, 4]])
        self.assertEqual(runs[1]["status"], "passed")
        self.assertTrue(all(run["status"] == "mismatch" for run in runs[2:]))
        self.assertEqual([row["attribution"] for row in analysis.report["blanks"]], ["matches"] * 2 + ["single"] * 3)
        context, advice = analysis.review[1][1], analysis.review[3][1]
        self.assertNotIn("现有证据不足", context)
        self.assertNotIn("该对照尚未通过全部验收", advice)
        for row in analysis.report["blanks"][2:]:
            self.assertTrue(row["counterfactual"])
            self.assertIn("参考组合已通过", row["analysis"])

    def test_photo_advice_distinguishes_corrected_result_from_counterfactual_probe(self):
        from app.services.photo_fill import PhotoFill, verify_photo_fill
        from app.services.python_sandbox import PythonTest, PythonCheck, CaseResult

        fill = PhotoFill("c", "int x = /*[1]*/ + /*[2]*/;", {1: "0", 2: "0"}, frozenset(),
                         {1: "1", 2: "1"}, frozenset({1, 2}))

        def result(values):
            cases = [CaseResult(name=name, status="passed" if value == "1" else "mismatch",
                                stdout=value, expected="1", exit_code=0) for name, value in zip("ab", values)]
            return PythonCheck(status="passed" if values == "11" else "mismatch", case_results=cases, detail="")

        def sandbox(_settings, source, _language, _test):
            expression = source.split("int x = ", 1)[1].split(";", 1)[0]
            return result("".join(expression.split(" + ")))

        for final in ("11", "10"):
            with self.subTest(final=final), patch("app.services.fill_analysis.run_c_sandbox", side_effect=sandbox):
                _, review = verify_photo_fill(self.settings, fill, PythonTest(), lambda _: result(final), "")
                advice = review[3][1]
                self.assertIn("单独退回本空则失败", advice)
                self.assertIn("同时替换 [1]、[2] 后，全部 2 组用例通过", advice)
                self.assertEqual("修正版复验（试跑 5）：全部 2 组用例通过" in advice, final == "11")

    def test_alternative_single_fixes_do_not_claim_a_unique_wrong_blank(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___)\n",
                   "answers": {1: "0", 2: "0"}, "references": {1: "1", 2: "1"},
                   "cases": [{"stdin": "", "expected": "1"}]}
        with self.http() as client:
            result = client.post("/api/fill-analysis/run", json=request).json()
        self.assertEqual(len(result["runs"]), 3)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["candidate", "candidate"])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["candidate", "candidate"])
        self.assertTrue(all(card["verdict"] == "待核对候选" for card in result["review_view"]["cards"]))
        self.assertTrue(all("无法唯一归因" in card["reason"] for card in result["review_view"]["cards"]))

    def test_four_coupled_logic_blanks_stay_conservative_within_five_run_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___ + ___4___)\n",
                   "answers": {1: "0", 2: "0", 3: "0", 4: "0"},
                   "references": {1: "1", 2: "1", 3: "1", 4: "1"},
                   "cases": [{"stdin": "", "expected": "4"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["待核对候选", "待核对候选", "待核对候选", "未验证"])

    def test_partial_references_keep_unreferenced_blanks_unverified(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___)\n",
                   "answers": {1: "0", 2: "0", 3: "0"},
                   "references": {1: "1"},
                   "cases": [{"stdin": "", "expected": "1"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 2)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["located", "unverified", "unverified"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["single", "unverified", "unverified"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["逻辑错", "未验证", "未验证"])

    def test_mixed_single_and_coupled_logic_blanks_stay_distinct_within_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        template = "n = int(input())\nif n < 0:\n    print(___1___)\nelse:\n    print(___2___ + ___3___)\n"
        request = {"language": "python", "template": template,
                   "answers": {1: "0", 2: "0", 3: "0"},
                   "references": {1: "-1", 2: "1", 3: "2"},
                   "cases": [{"name": "负数分支", "stdin": "-2", "expected": "-1"},
                             {"name": "正数分支", "stdin": "2", "expected": "3"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertLessEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["located", "candidate", "candidate"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["single", "combination", "combination"])
        self.assertEqual([card["verdict"] for card in result["review_view"]["cards"]],
                         ["逻辑错", "组合候选", "组合候选"])

    def test_c_five_blank_demo_three_right_two_wrong_locates_both_logic_errors(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        template = (
            "#include <stdio.h>\nint main(void) {\n"
            "    int a[5];\n"
            "    int *p = /*[1]*/;\n"
            "    for (int i = 0; i < 5; ++i) {\n"
            '        if (scanf("%d", /*[2]*/) != 1) return 1;\n'
            "    }\n"
            "    int sum = 0;\n"
            "    int best = /*[3]*/;\n"
            "    for (int i = 0; /*[4]*/; ++i) {\n"
            "        if (*(p + i) > 0) sum += *(p + i);\n"
            "        if (/*[5]*/) best = *(p + i);\n"
            "    }\n"
            '    printf("SUM %d MAX %d\\n", sum, best);\n'
            "    return 0;\n"
            "}\n"
        )
        references = {1: "a", 2: "p + i", 3: "*p", 4: "i < 5", 5: "*(p + i) > best"}
        answers = {**references, 4: "i < 4", 5: "*(p + i) < best"}
        request = {
            "language": "c",
            "template": template,
            "task_note": "指针遍历 5 个整数，统计正数之和并求最大值",
            "answers": answers,
            "references": references,
            "cases": [
                {"name": "用例 1", "stdin": "5 5 5 5 5\n", "expected": "SUM 25 MAX 5\n"},
                {"name": "用例 2", "stdin": "1 3 5 2 -1\n", "expected": "SUM 11 MAX 5\n"},
            ],
        }
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        model.assert_not_called()
        result = response.json()
        self.assertEqual(len(result["runs"]), 4)
        self.assertEqual(result["runs"][1]["status"], "passed")
        self.assertEqual([row["classification"] for row in result["blanks"]],
                         ["matches", "matches", "matches", "located", "located"])
        self.assertEqual([row["attribution"] for row in result["blanks"]],
                         ["matches", "matches", "matches", "single", "single"])
        view = result["review_view"]
        self.assertEqual(view["passed"], [1, 2, 3])
        self.assertEqual([(card["id"], card["verdict"]) for card in view["cards"]],
                         [(4, "逻辑错"), (5, "逻辑错")])

    def test_extract_photo_fill_accepts_colon_multiline_json_uppercase_lang_and_omitted_uncertain(self):
        from app.services.photo_fill import extract_photo_fill
        reply = (
            "[图片填空]：\n"
            "{\n"
            '  "language": "C",\n'
            '  "template": "int main(void) { return /*[1]*/; }",\n'
            '  "answers": {"1": "1"},\n'
            '  "references": {"1": "0"}\n'
            "}\n"
            "[文件名: main.c]\n```c\nint main(void) { return 0; }\n```\n"
        )
        cleaned, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.language, "c")
        self.assertEqual(fill.answers, {1: "1"})
        self.assertEqual(fill.references, {1: "0"})
        self.assertNotIn("[图片填空]", cleaned)

        fenced_reply = (
            "[图片填空]\n```json\n"
            '{"language":"C","template":"int a = /* [1] */; int b = /* [2] */;",'
            '"answers":{"[1]":0,"空2":0},"references":{"1":"0","2":"0"}}\n'
            "```\n[文件名: main.c]\n```c\nint a = 0; int b = 0;\n```\n"
        )
        cleaned2, fill2, detected2 = extract_photo_fill(fenced_reply)
        self.assertTrue(detected2)
        self.assertIsNotNone(fill2)
        self.assertIsNone(fill2.problem)
        self.assertEqual(fill2.answers, {1: "0", 2: "0"})
        self.assertNotIn("[图片填空]", cleaned2)

        alt_markers_reply = (
            '[图片填空]{"version":2,"language":"c","visible_ids":[1,2,3],'
            '"template":"int a = _____(1)_____;\\nint b = /* (2) */;\\nint c = (3)____;\\n",'
            '"answers":{"1":"0","2":"1","3":"2"},"uncertain":[],"references":{"1":"0","2":"0","3":"0"},'
            '"anchors":{"1":{"line":1,"text":"int a = _____(1)_____;"},"2":{"line":2,"text":"int b = /* (2) */;"},"3":{"line":3,"text":"int c = (3)____;"}}}\n'
            "[文件名: main.c]\n```c\nint a = 0;\nint b = 0;\nint c = 0;\n```\n"
        )
        cleaned3, fill3, detected3 = extract_photo_fill(alt_markers_reply)
        self.assertTrue(detected3)
        self.assertIsNotNone(fill3)
        self.assertIsNone(fill3.problem)
        self.assertEqual(fill3.answers, {1: "0", 2: "1", 3: "2"})
        self.assertFalse(fill3.uncertain)
        self.assertNotIn("[图片填空]", cleaned3)

    def test_logic_blanks_locate_independent_case_effects_within_budget(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": 'n=int(input())\nif n < 0:\n print(___1___)\nelse:\n print(___2___)\n',
                   "answers": {1: "0", 2: "0"}, "references": {1: "-1", 2: "1"},
                   "cases": [{"name": "负数分支", "stdin": "-2", "expected": "-1"},
                             {"name": "正数分支", "stdin": "2", "expected": "1"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertLessEqual(len(result["runs"]), 5)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["located", "located"])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["single", "single"])
        self.assertEqual([row["recovered_cases"] for row in result["blanks"]], [[0], [1]])
        self.assertTrue(all(card["verdict"] == "逻辑错" for card in result["review_view"]["cards"]))

    def test_logic_three_blank_combination_is_candidate_not_three_unique_errors(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional")
        request = {"language": "python", "template": "print(___1___ + ___2___ + ___3___)\n",
                   "answers": {1: "0", 2: "0", 3: "0"}, "references": {1: "1", 2: "1", 3: "1"},
                   "cases": [{"stdin": "", "expected": "3"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual(result["runs"][-1]["compared"], [1, 2, 3])
        self.assertEqual([row["attribution"] for row in result["blanks"]], ["combination"] * 3)
        self.assertEqual([row["classification"] for row in result["blanks"]], ["candidate"] * 3)
        self.assertIn("组合候选", result["review_view"]["summary"])

    def test_compact_review_aggregates_three_errors_and_keeps_evidence(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        template = ('#include <stdio.h>\nint main(void) {\n'
                    '    int a[3] = {2, -1, 4};\n    int *p = /*[1]*/;\n'
                    '    int total = /*[2]*/;\n    for (int i = 0; /*[3]*/; ++i) {\n'
                    '        total += /*[4]*/;\n    }\n    printf("%d\\n", /*[5]*/);\n    return 0;\n}\n')
        request = {"language": "c", "template": template,
                   "answers": {1: "a", 2: "0 +", 3: "i < / 3", 4: "*(p + / i)", 5: "total"},
                   "references": {1: "a", 2: "0", 3: "i < 3", 4: "*(p + i)", 5: "total"},
                   "cases": [{"stdin": "", "expected": "5\n"}]}
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        view = result["review_view"]
        self.assertEqual(view["passed"], [1, 5])
        self.assertEqual([card["id"] for card in view["cards"]], [2, 3, 4])
        self.assertEqual([card["classification"] for card in view["cards"]], ["located"] * 3)
        self.assertIn("第 [2][3][4] 空已实测判错", view["summary"])
        self.assertIn("对照修正后用例通过", view["summary"])
        self.assertNotIn("EXP-", json.dumps(view["cards"], ensure_ascii=False))
        self.assertNotIn("试跑 1", view["summary"])
        self.assertIn("试跑 1", view["details"])
        self.assertIn("error:", view["details"])
        self.assertEqual(view["evidence"]["runs"], result["runs"])
        self.assertEqual(view["evidence"]["runs"][-1]["cases"][0]["actual"], "5\n")
        model.assert_not_called()
        from app.services import python_result_window as window
        import tkinter as tk
        from tkinter import ttk
        self.addCleanup(gc.collect)
        root = tk.Tk()
        root.withdraw()
        try:
            tabs = ttk.Notebook(root)
            page = window.add_compact_review(tabs, view)
            panel = next(child for child in page.winfo_children()
                         if any(isinstance(item, tk.Text) for item in child.winfo_children()))
            text = next(item for item in panel.winfo_children() if isinstance(item, tk.Text))
            self.assertEqual(text.tag_cget("detail", "elide"), "1")
            footer = page.winfo_children()[1]
            toggle = next(item for item in footer.winfo_children() if isinstance(item, ttk.Checkbutton))
            toggle.invoke()
            self.assertEqual(text.tag_cget("detail", "elide"), "0")
            toggle.invoke()
            self.assertEqual(text.tag_cget("detail", "elide"), "1")
        finally:
            root.destroy()

    def setUp(self):
        directory = TemporaryDirectory(prefix="visionsoul-fill-test-")
        self.addCleanup(directory.cleanup)
        self.settings = Settings(_env_file=None, mistake_profile="test",
                                 chat_database_path=Path(directory.name) / "chat.sqlite3",
                                 local_source_workspace=Path(directory.name) / "workspace")
        self.origin = "http://127.0.0.1:8765"
        overrides = patch.dict(app.dependency_overrides, {get_settings: lambda: self.settings})
        overrides.start()
        self.addCleanup(overrides.stop)
        self.enterContext(patch("app.services.local_ide.open_source_editor"))
        self.viewer = self.enterContext(patch("app.services.local_ide.show_sandbox_result", return_value=True))

    def http(self):
        async def local(scope, receive, send):
            await app({**scope, "client": ("127.0.0.1", 40000)}, receive, send)
        return TestClient(local, base_url=self.origin, headers={"Origin": self.origin})

    def test_c_five_blanks_map_compiler_and_logic_errors(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=REQUEST)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        by_id = {item["id"]: item for item in result["blanks"]}
        self.assertEqual(result["submission"]["language"], "c")
        self.assertRegex(result["submission"]["id"], r"^[a-f0-9]{32}$")
        self.assertEqual([by_id[i]["status"] for i in range(1, 6)],
                         ["matches", "suspect", "suspect", "matches", "matches"])
        self.assertEqual([by_id[i]["classification"] for i in range(1, 6)],
                         ["matches", "located", "located", "matches", "matches"])
        self.assertEqual(by_id[2]["answer"], "p + / i")
        self.assertEqual([run["number"] for run in result["runs"]], [1, 2, 3])
        self.assertIn(0, by_id[2]["evidence_runs"])
        self.assertIn("落在本空", by_id[2]["analysis"])
        self.assertIn("i < end", by_id[3]["hint"])
        self.assertIn("EXP-POINTER-BOUND", {hit["id"] for hit in by_id[3]["experiences"]})
        self.assertEqual([(run["changed"], run["status"]) for run in result["runs"]],
                         [([], "failed"), ([2], "mismatch"), ([2, 3], "passed")])
        self.assertEqual(result["runs"][1]["cases"][0]["actual"], "4 3 2 1 5\n")
        path = self.settings.mistake_database_path
        self.assertTrue(path.exists())
        self.assertFalse(path.with_name("mistakes.sqlite3").exists())
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT slot FROM mistakes ORDER BY slot").fetchall(), [(2,), (3,)])
            snapshot = json.loads(db.execute("SELECT snapshot FROM attempts").fetchone()[0])
            self.assertEqual(snapshot["evidence"]["runs"], result["runs"])
        model.assert_not_called()
        self.viewer.assert_called_once()
        (target, original), desktop = self.viewer.call_args
        self.assertTrue(result["desktop"]["opened"])
        self.assertEqual(str(target), result["desktop"]["source_path"])
        self.assertEqual((original.status, original.phase), ("failed", "compile"))
        self.assertEqual(list(map(list, desktop["wrong_explanation"])), result["wrong_explanation"])
        self.assertEqual([heading for heading, _ in desktop["fill_outline"]], ["题意与整体思路", "代码流程"])
        self.assertNotIn("explanation", desktop)
        self.assertEqual(len(desktop["wrong_explanation"]), 4)
        self.assertIn("预期 5 4 3 2 1｜实际 4 3 2 1 5", desktop["wrong_explanation"][0][1])
        self.assertIn("EXP-POINTER-BOUND", desktop["wrong_explanation"][2][1])
        self.assertIn("试跑 1 · 原始作答", desktop["wrong_explanation"][0][1])
        self.assertIn("本轮用例符合预期 [1]、[4]、[5]", desktop["wrong_explanation"][0][1])
        saved = target.read_text(encoding="utf-8-sig")
        self.assertIn("p + / i", saved)
        self.assertEqual(source_snapshot(desktop["run_id"])[0], saved)
        print("five_blank_summary", json.dumps({
            "elapsed_ms": result["elapsed_ms"],
            "runs": [(run["status"], run["elapsed_ms"]) for run in result["runs"]],
            "diagnostic": result["runs"][0]["diagnostic"].splitlines()[0],
        }, ensure_ascii=False))

    def test_python_without_reference_keeps_uncompared_candidates(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "a = ___1___\nb = ___2___\nprint(a + b)\n",
                   "answers": {1: "1", 2: "1"}, "cases": [{"stdin": "", "expected": "4\n"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual([item["status"] for item in result["blanks"]], ["not_compared", "not_compared"])
        self.assertEqual([item["classification"] for item in result["blanks"]], ["unverified", "unverified"])
        self.assertEqual(len(result["runs"]), 1)
        locations = result["wrong_explanation"][0][1]
        self.assertIn("未验证", locations)
        self.assertNotIn("待核对候选", locations)
        self.assertIn("[1]（第 1 行）", locations)
        self.assertIn("[2]（第 2 行）", locations)
        self.assertIn("预期 4｜实际 2", locations)
        self.assertNotIn("[1]", result["wrong_explanation"][2][1])

    def test_no_output_c_failure_preserves_run_stage_and_exit_code(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        request = {"language": "c", "template": "int main(void) { return /*[1]*/; }\n",
                   "answers": {1: "7"}, "cases": [{"stdin": "", "expected": ""}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        case = result["runs"][0]["cases"][0]
        self.assertEqual((case["phase"], case["exit_code"], case["actual"]), ("run", 7, ""))
        self.assertIn("运行阶段｜退出码 7", result["wrong_explanation"][0][1])
        self.assertEqual(result["blanks"][0]["status"], "not_compared")

    def test_long_output_keeps_first_difference_and_quoted_markers_are_literal(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        prefix = "A" * 1250 + "___2___"
        request = {"language": "python", "template": 'print("A" * 1250 + "___2___" + ___1___)\n',
                   "answers": {1: '"X"'}, "cases": [{"stdin": "", "expected": prefix + "Y\n"}]}
        self.viewer.return_value = False
        with self.http() as client, patch("app.api.routes.fill_analysis.DeepSeekClient") as model:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        model.assert_not_called()
        result = response.json()
        self.assertFalse(result["desktop"]["opened"])
        self.assertEqual([blank["id"] for blank in result["blanks"]], [1])
        diff = result["runs"][0]["cases"][0]["difference"]
        self.assertEqual((diff["line"], diff["column"]), (1, len(prefix) + 1))
        self.assertIn("【X】", diff["actual"])
        self.assertIn("【Y】", diff["expected"])
        self.assertIn("首个差异", result["wrong_explanation"][0][1])

    def test_sandbox_and_unasserted_runs_are_labeled_without_coupling(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "print(input(), ___1___)\n",
                   "answers": {1: "1"}, "cases": [{"stdin": "", "expected": "x 1\n"}]}
        with self.http() as client:
            missing_input = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(missing_input["blanks"][0]["status"], "awaiting_input")
            self.assertEqual(missing_input["blanks"][0]["classification"], "unverified")
            request["cases"] = [{"stdin": "x\n", "expected": None}]
            unasserted = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(unasserted["blanks"][0]["status"], "ran")
            self.assertEqual(unasserted["blanks"][0]["classification"], "unverified")
            with patch.dict(app.dependency_overrides, {get_settings: lambda: self.settings.model_copy(
                    update={"python_sandbox_runtime": self.settings.local_source_workspace / "missing"})}):
                unavailable = client.post("/api/fill-analysis/run", json=request).json()
            self.assertEqual(unavailable["blanks"][0]["status"], "unavailable")
            self.assertEqual(unavailable["blanks"][0]["classification"], "unverified")

    def test_independent_compiler_diagnostics_map_to_each_blank(self):
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        request = {"language": "c", "template": "int main(void) {\n int a = 0 + /*[1]*/;\n int b = 0 + /*[2]*/;\n return a + b;\n}\n",
                   "answers": {1: "/ 1", 2: "/ 2"}, "references": {1: "0", 2: "0"},
                   "cases": [{"stdin": "", "expected": ""}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual([(site["line"], site["blanks"]) for site in result["runs"][0]["diagnostics"]], [(2, [1]), (3, [2])])
        self.assertEqual([blank["comparison_runs"] for blank in result["blanks"]], [[1], [2]])
        self.assertEqual(result["runs"][-1]["status"], "passed")
        self.assertIn("第 2 行", result["wrong_explanation"][2][1])
        self.assertIn("第 3 行", result["wrong_explanation"][2][1])

    def test_joint_comparison_uses_fifth_run_and_reports_uncompared_blanks(self):
        if not (self.settings.python_sandbox_runtime / "python.wasm").is_file():
            self.skipTest("Python WASI is optional on this machine")
        request = {"language": "python", "template": "print(___1___ * ___2___ + 0 * (___3___ + ___4___))\n",
                   "answers": {1: "2", 2: "2", 3: "0", 4: "0"}, "references": {1: "3", 2: "3", 3: "1", 4: "1"},
                   "cases": [{"stdin": "", "expected": "9\n"}]}
        with self.http() as client:
            response = client.post("/api/fill-analysis/run", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(len(result["runs"]), 5)
        self.assertEqual((result["runs"][-1]["compared"], result["runs"][-1]["status"]), ([1, 2], "passed"))
        self.assertEqual([blank["status"] for blank in result["blanks"]], ["coupled", "coupled", "unresolved", "not_compared"])
        self.assertEqual([blank["classification"] for blank in result["blanks"]],
                         ["candidate", "candidate", "candidate", "unverified"])
        self.assertEqual([blank["comparison_runs"] for blank in result["blanks"]], [[1, 4], [2, 4], [3], []])

    def test_multiline_answer_maps_later_column_and_duplicate_ids_are_rejected(self):
        template = "x=___1___; y=___2___"
        blanks = template_blanks(template)
        source, spans = filled_source(template, blanks, {1: "1\n", 2: "?"})
        self.assertEqual(site_blanks(source, spans, 2, 5), ([2], True))
        with self.assertRaisesRegex(ValueError, "重复"):
            template_blanks("/*[3]*/ ___3___")
        python_text = "s = '''___2___'''\n# ___3___\nx = ___1___"
        self.assertEqual([blank.id for blank in template_blanks(python_text, "python")], [1])
        c_text = r'puts("\"/*[2]*/"); // ___3___' + "\nint a = /*[1]*/;"
        self.assertEqual([blank.id for blank in template_blanks(c_text, "c")], [1])

    def test_viewer_process_without_ready_message_reports_startup_failure(self):
        with subprocess.Popen([sys.executable, "-B", "-c", "raise SystemExit(7)"], stdout=subprocess.PIPE) as viewer:
            self.assertFalse(viewer_started(viewer))
            self.assertEqual(viewer.wait(), 7)

    def test_reverse_limit_card_uses_actual_input_and_preserves_output_comparison(self):
        from app.services.python_result_window import card_result
        lines = ['scanf("%d", &n); i=0; j=n-1; while(i<j){', 't=a[i];a[i]=a[j];a[j]=t;', 'i--;', 'j++;']
        card = dict(id=2, line=3, answer="i--", replacement="i++", attribution="isolated", reason="待核对")
        case = dict(stdin="3\n5 8 1", name="逆序", expected="1 8 5", actual="", status="limit")
        runs = [dict(compared=[2], cases=[case]), dict(status="passed", cases=[dict(case, status="passed", actual="1 8 5")])]
        self.assertIn("从 0 变为 -1", card_result(card, runs, lines))
        card.update(line=4, answer="j++", replacement="j--")
        self.assertIn("从 2 变为 3", card_result(card, runs, lines))
        self.assertIn("未输出", card_result(card, runs, []))
        case.update(status="mismatch", actual="5 8 1")
        self.assertIn("从「5 8 1」变为「1 8 5」", card_result(card, runs, lines))

    def test_card_context_distinguishes_index_direction_count_and_parity(self):
        from app.services.python_result_window import card_context

        def explain(old, new, action, status="located"):
            card = dict(line=2, answer=old, replacement=new, classification=status)
            return card_context(card, ["for(i=0;i<n-1;i++){", f"if({old})", action])

        swap = "temp=a[i]; a[i]=a[i+1]; a[i+1]=temp;"
        fixed = explain("a[0]>a[i]", "a[i]>a[i+1]", swap)
        self.assertIn("固定在首位", fixed)
        self.assertIn("相邻的 a[i] 和 a[i+1]", fixed)
        self.assertIn("顺序已经正确", explain("a[i]<a[i+1]", "a[i]>a[i+1]", swap))
        self.assertIn("0 不应计入", explain("a[i]>=0", "a[i]>0", "positiveCount++;"))
        self.assertIn("除以 3 余 1", explain("a[i]%3==1", "a[i]%3==0", "count3++;"))
        lines = ["i=0; j=n-1; while(i<j){", "t=a[i]; a[i]=a[j]; a[j]=t;", "i--;", "j++;"]
        for line, old, new, move in [(3, "i--", "i++", "向右"), (4, "j++", "j--", "向左")]:
            card = dict(line=line, answer=old, replacement=new, classification="located")
            self.assertIn(f"使用 {new} {move}", card_context(card, lines))
        self.assertIn("余数不为 0", explain("n%2==0", "n%2!=0", 'printf("%d是奇数",n);'))
        self.assertNotIn("走错", explain("n%2==0", "n%2!=0", 'printf("%d是奇数",n);', "candidate"))

    def test_tk_fill_and_complete_explanation_keep_four_ordered_tabs(self):
        # Release Tk cycles on the test thread before the next TestClient starts a worker.
        self.addCleanup(gc.collect)
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError:
            self.skipTest("Tk is optional")
        from app.services import python_result_window as window

        common = {"name": "sample.c", "language": "C", "editor_path": "sample.c",
                  "status": "passed", "case_source": "model", "detail": "",
                  "stdout": "", "stderr": "", "case_results": [], "run_id": "test", "origin": self.origin}
        for fill, partial in ((True, False), (True, True), (False, False)):
            with self.subTest(fill=fill, partial=partial):
                try:
                    root = tk.Tk()
                except tk.TclError:
                    self.skipTest("Tk requires a desktop")
                root.withdraw()
                extra = ({"wrong_explanation": [("实测", "试跑 1 · 通过")],
                          "fill_outline": [("代码流程", "输入、计算、输出")]}
                         if fill else {"explanation": ["思路", "代码", "样例", "易错点"]})
                if partial:
                    extra["review_view"] = {"provisional_ids": [1, 2, 3, 4]}
                    extra["wrong_explanation"] = [
                        ("一、错误定位与实测证据", "第 [1]、[2]、[3]、[4] 空暂用参考补齐。"),
                        ("二、上下端代码联系分析", "Ab3!c"),
                        ("三、核心错误点定性", "输出变量选错"),
                        ("四、更正思路与修改建议", "将 upper 改为 lower"),
                    ]
                payload = BytesIO(json.dumps({**common, **extra}).encode())
                try:
                    with (patch.object(window.tk, "Tk", return_value=root), patch.object(window, "arrange"),
                          patch.object(window, "sys", SimpleNamespace(stdin=SimpleNamespace(buffer=payload), stdout=None)),
                          patch.object(root, "mainloop")):
                        window.main()
                    tabs = next(child for child in root.winfo_children() if isinstance(child, ttk.Notebook))
                    selected = root.nametowidget(tabs.select())
                    labels = [tabs.tab(tab, "text") for tab in tabs.tabs()]
                    if fill:
                        self.assertEqual(labels, ["AI 自测", "手动试跑", "整题讲解", "错题讲解"])
                        self.assertEqual(tabs.tab(selected, "text"), "错题讲解")
                        toolbar, content = selected.winfo_children()
                        report = next(child for child in content.winfo_children() if isinstance(child, tk.Text))
                        self.assertNotIn("代码流程", report.get("1.0", "end"))
                        if partial:
                            for heading, body in extra["wrong_explanation"]:
                                self.assertIn(heading, report.get("1.0", "end"))
                                self.assertIn(body, report.get("1.0", "end"))
                        explanation = root.nametowidget(tabs.tabs()[2])
                        panel = explanation.winfo_children()[1]
                        outline = next(child for child in panel.winfo_children() if isinstance(child, tk.Text))
                        self.assertIn("代码流程", outline.get("1.0", "end"))
                        self.assertIn("输入、计算、输出", outline.get("1.0", "end"))
                    else:
                        self.assertIn("整题讲解", labels)
                        self.assertEqual(tabs.tab(selected, "text"), "整题讲解")
                        self.assertEqual(labels[-2:], ["错题讲解", "样例推演"])
                        def contents(page):
                            panel = page.winfo_children()[1]
                            return next(w for w in panel.winfo_children() if isinstance(w, tk.Text)).get("1.0", "end")
                        self.assertNotIn("样例", contents(selected))
                        self.assertIn("易错点", contents(selected))
                        tabs.select(tabs.tabs()[-1])
                        self.assertIn("样例执行过程推演\n样例", contents(root.nametowidget(tabs.select())))
                finally:
                    root.destroy()

    def test_transcription_requests_one_model_call_and_keeps_draft_editable(self):
        with (self.http() as client,
              patch("app.api.routes.fill_analysis.image_part", return_value={"type": "image_url"}),
              patch("app.api.routes.fill_analysis.DeepSeekClient") as model):
            model.return_value.complete.return_value = ModelReply(
                answer='{"template":"int n = /*[1]*/;","note":"请核对原图"}', model="fixture")
            response = client.post("/api/fill-analysis/template", json={"language": "c", "image_ids": ["a" * 32]})
            rejected = client.post("/api/fill-analysis/run", json=REQUEST, headers={"Origin": "http://example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["template"], "int n = /*[1]*/;")
        self.assertEqual(rejected.status_code, 403)
        model.return_value.complete.assert_called_once()


    def test_unmarked_c_recover_missing_semicolon_and_wrong_counter(self):
        self._check_counter_photo(unmarked=True)

    def test_end_labels_c_recover_missing_semicolon_and_wrong_counter(self):
        self._check_counter_photo(unmarked=False)

    def test_gets_photo_with_guard_and_newline_loop_runs_original_and_corrected(self):
        self._check_counter_photo(unmarked=True, legacy_input=True)

    def test_input_loop_guard_only(self):
        from app.services.photo_fill import _same_solution
        prefix = 'for(i=0;i<n;i++)'
        raw = prefix + 'scanf("%d",&a[i]);'
        guarded = prefix + '{if(scanf("%d",&a[i])!=1)return 1;}'
        self.assertTrue(_same_solution(raw, guarded, "c"))
        for changed in (guarded.replace("a[i]", "a[0]"), guarded.replace("i<n", "i<=n"),
                        guarded.replace("return 1;", "return 1;sum+=a[i];")):
            self.assertFalse(_same_solution(raw, changed, "c"))

    def test_gbk_console_does_not_interrupt_photo_recovery(self):
        from io import TextIOWrapper
        from app.services.photo_fill import extract_photo_fill
        data = dict(language="c", template="int x; // ⑪", answers={"1": "⑪"})
        with TextIOWrapper(BytesIO(), encoding="gbk") as console, patch("sys.stdout", console), self.assertLogs("app.services.photo_fill"):
            _, fill, detected = extract_photo_fill("[图片填空]" + json.dumps(data))
        self.assertTrue(detected)
        self.assertIsNone(fill)

    def test_input_guards_preserve_skeleton_and_reject_other_edits(self):
        from app.services.photo_fill import _same_solution, extract_photo_fill

        original = 'int main(void){int a,b; scanf("%d%d",&a,&b); return a+b;}'
        safe = original.replace('scanf("%d%d",&a,&b);', 'if(scanf("%d%d",&a,&b)!=2) return 1;')
        data = dict(language="c", template=original.replace("&b", "/*[1]*/"),
                    answers={1: "b"}, references={1: "&b"})
        for solution, allowed in ((safe, True), (safe.replace("return 1;", "{return 0;}"), True),
                                  (safe.replace("!=2", "!=1"), False), (safe.replace("&b", "&a"), False),
                                  (safe.replace("int a,b", "int a=0,b"), False),
                                  (safe.replace("return 1;", "{b=0;return 1;}"), False),
                                  (safe.replace("a+b", "a-b"), False)):
            with self.subTest(solution=solution):
                reply = "[图片填空]" + json.dumps(data) + "\n[文件名: main.c]\n```c\n" + solution + "\n```"
                _, fill, _ = extract_photo_fill(reply)
                self.assertEqual(fill.problem is None, allowed)

        original = "#include <stdio.h>\nint main(void){char str[100]; gets(str); puts(str); return 0;}"
        read = "if(fgets(str,sizeof(str),stdin)==NULL){return 1;}"
        trim = r"size_t len=strlen(str); if(len>0 && str[len-1]=='\n'){str[len-1]='\0';}"
        safe = "#include <string.h>\n" + original.replace("gets(str);", read + trim)
        self.assertTrue(_same_solution(original, safe, "c"))
        self.assertTrue(_same_solution(original, safe.replace(trim, r"""str[strcspn(str,"\n")]='\0';"""), "c"))
        loop = r"int j=0; while(str[j] && str[j]!='\n') ++j; str[j]='\0';"
        self.assertTrue(_same_solution(original, original.replace("gets(str);",
            "if(!fgets(str,100,stdin)) return 1;" + loop), "c"))
        self.assertFalse(_same_solution(original.replace("char str[100]", "char *str"),
                                        safe.replace("char str[100]", "char *str"), "c"))
        for changed in (safe.replace("sizeof(str)", "101"), safe.replace("fgets(str", "fgets(other"),
                        safe.replace("stdin", "other"), safe.replace("len>0", "len>1"),
                        safe.replace("puts(str)", "puts(other)"), safe.replace(trim, ""),
                        safe.replace("return 1;", "str[0]=0; return 1;"), safe.replace("puts", "len++;puts")):
            with self.subTest(changed=changed):
                self.assertFalse(_same_solution(original, changed, "c"))

    def _check_counter_photo(self, *, unmarked, legacy_input=False):
        from app.services.c_sandbox import run_c_sandbox
        from app.services.photo_fill import extract_photo_fill, verify_photo_fill
        from app.services.python_sandbox import PythonTest

        template = r"""#include <stdio.h>
int main(void) {
    char s[64];
    int i = 0, upper = 0, lower = 0;
    scanf("%63s", s);
    while (s[i] != '\0') { // 填空题①
        if (s[i] >= 'A' && s[i] <= 'Z') upper++; // 填空题②
        if (s[i] >= 'a' && s[i] <= 'z') lower++; // 填空题③
        i++ // 填空题④
    }
    printf("upper=%d\n", upper);
    printf("lower=%d\n", upper); // 填空题⑤
    return 0;
}"""
        if legacy_input:
            template = template.replace('scanf("%63s", s);', 'gets(str);').replace("s[", "str[")
        answers = {"①": r"s[i] != '\0'", "②": "upper++", "③": "lower++", "④": "i++", "⑤": "upper"}
        if legacy_input:
            answers["①"] = r"str[i] != '\0'"
        refs = {**answers, "④": "i++;", "⑤": "lower"}
        anchors = {line[-1]: {"text": line} for line in template.splitlines() if "// 填空题" in line}
        anchors["④"]["text"] = "i++"
        data = dict(version=2, language="c", template=template, answers=answers, references=refs,
                    anchors=anchors, visible_ids=list(answers), uncertain=[])
        code = "\n".join(line.split(" //")[0] for line in template.splitlines())
        if unmarked:
            data["template"] = code
            data["anchors"] = {key: {"line": str(n), "text": code.splitlines()[n - 1]}
                               for key, n in zip(answers, (6, 7, 8, 9, 12))}
            data["anchors"]["⑤"]["text"] = r'printf("lower=%d\n", /*[5]*/);'
        code = code.replace("    i++\n", "    i++;\n").replace(r'"lower=%d\n", upper', r'"lower=%d\n", lower')
        if legacy_input:
            code = code.replace("gets(str);", r"""if (fgets(str, sizeof(str), stdin) == NULL) { return 1; }
    int k = 0;
    while (str[k] != '\0') {
        if (str[k] == '\n') { str[k] = '\0'; break; }
        k++;
    }""")
        reply = "[图片填空]" + json.dumps(data) + "\n[文件名: main.c]\n```c\n" + code + "\n```"
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertFalse(fill.uncertain)
        self.assertEqual(fill.numbers, frozenset(range(1, 6)))
        self.assertEqual(fill.answers[4], "i++")
        self.assertEqual(fill.references[4], "i++;")
        self.assertEqual(fill.answers[5], "upper")
        self.assertNotIn("// 填空题", fill.template)
        self.assertIn("    /*[4]*/\n", fill.template)
        self.assertIn(r'printf("lower=%d\n", /*[5]*/);', fill.template)
        original, _ = filled_source(fill.template, template_blanks(fill.template, "c"), fill.answers)
        self.assertEqual(original, "\n".join(line.split(" //")[0] for line in template.splitlines()))
        if not self.settings.c_sandbox_compiler.is_file():
            self.skipTest("WASM compiler is optional on this machine")
        test = PythonTest(cases=[dict(name="mixed", stdin="Abb", expected="upper=1\nlower=2\n"),
                                 dict(name="equal", stdin="Ab", expected="upper=1\nlower=1\n")])
        if legacy_input:
            test = PythonTest(cases=[*test.cases, dict(name="spaces", stdin="A bbc\n", expected="upper=1\nlower=3\n")])
        corrected, review = verify_photo_fill(self.settings, fill, test,
            lambda cases: run_c_sandbox(self.settings, code, "c", cases), "统计大小写字母")
        self.assertEqual(corrected.status, "passed")
        runs = review.view["evidence"]["runs"]
        if legacy_input:
            self.assertIn("gets(str);", review.view["evidence"]["source"])
            self.assertIn("WASI 不支持 gets", review.view["details"])
            self.assertNotIn("undeclared function 'gets'", runs[0]["diagnostic"])
            self.assertEqual(runs[0]["diagnostics"][0]["blanks"], [4])
        self.assertEqual([r["status"] for r in runs], ["failed", "mismatch", "passed", "passed"])
        self.assertTrue(runs[0]["syntax"])
        self.assertEqual(runs[1]["cases"][0]["actual"].strip(), "upper=1\nlower=1")
        self.assertEqual([(c["id"], c["classification"]) for c in review.view["cards"]],
                         [(4, "located"), (5, "located")])

    def test_unmarked_unique_answers_and_anchor_disambiguation(self):
        from app.services.photo_fill import parse_photo_fill

        code = 'int upper = 0;\nprintf("upper", upper);\nprintf("lower", upper);'
        data = dict(language="c", template=code, answers={"⑤": "upper"}, references={"⑤": "lower"})
        for anchor in ({"line": 3}, {"line": 3, "text": "upper"}, {"text": 'printf("lower", upper);'},
                       {"line": "3", "text": 'printf("lower", /*[5]*/);'}):
            with self.subTest(anchor=anchor):
                fill = parse_photo_fill(json.dumps({**data, "anchors": {"⑤": anchor}}))
                self.assertEqual(fill.template, 'int upper = 0;\nprintf("upper", upper);\nprintf("lower", /*[5]*/);')
        data = dict(language="c", template='// i++\nprintf("upper");\ni++\nshow(upper); /* upper */',
                    answers={"④": "i++", "⑤": "upper"}, references={"④": "i++;", "⑤": "lower"})
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.template, '// i++\nprintf("upper");\n/*[4]*/\nshow(/*[5]*/); /* upper */')
        py = dict(language="python", template='x = 13\nprint("x", x)', version=2, visible_ids=[2, 8],
                  answers={"②": 13, "⑧": "x"}, anchors={"⑧": {"line": 2, "text": 'print("x", x)'}})
        fill = parse_photo_fill(json.dumps(py))
        self.assertEqual(fill.template, 'x = ___2___\nprint("x", ___8___)')
        self.assertFalse(fill.uncertain)

    def test_unmarked_rejects_ambiguity_overlaps_and_anchor_drift(self):
        from app.services.photo_fill import parse_photo_fill

        data = dict(language="c", template="int upper;\nshow(upper);", answers={"1": "upper"})
        for changes in ({}, {"anchors": {"1": {"line": 9}}},
                        {"anchors": {"1": {"line": 1, "text": "show(upper);"}}},
                        {"template": "show(upper, upper);", "anchors": {"1": {"line": 1}}},
                        {"template": "upper++;", "answers": {"1": "upper++", "2": "upper"}},
                        {"template": "i++;", "answers": {"1": "i+"}},
                        {"template": "x = 0.5;", "answers": {"1": "0"}},
                        {"template": "show(uppercase); // upper"}, {"template": 'puts("upper");'},
                        {"template": "show(lower);", "references": {"1": "lower"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse_photo_fill(json.dumps({**data, **changes}))

    def test_unmarked_failure_preview_is_bounded_and_actionable(self):
        from app.services.photo_fill import extract_photo_fill

        data = dict(language="c", template="int x;\n" * 200 + "upper++;\nshow(upper);",
                    answers={"5": "upper"}, references={"5": "lower"}, unrelated="private-value")
        with self.assertLogs("app.services.photo_fill", level="WARNING") as logs, patch("builtins.print") as terminal:
            _, fill, detected = extract_photo_fill("[图片填空]" + json.dumps(data))
        self.assertTrue(detected)
        self.assertIsNone(fill)
        for message in (logs.output[0], terminal.call_args.args[0]):
            self.assertIn("空位 [5] 原答匹配多处", message)
            self.assertNotIn("private-value", message)
            preview = json.loads(message.split("preview=", 1)[1])
            self.assertIn("template", preview["keys"])
            self.assertEqual(preview["answers"], {"5": "upper"})
            self.assertEqual(preview["references"], {"5": "lower"})
            self.assertIn("show(upper);", preview["template_tail"])
            self.assertIn("int x;", preview["template_middle"])
            self.assertLess(len(message), len(data["template"]))

    def test_end_labels_variants_and_ambiguous_matches(self):
        from app.services.photo_fill import parse_photo_fill

        for lang, comment, marker in (("c", "//", "/*[10]*/"), ("python", "#", "___10___")):
            for label in ("填空题⑩", "填空10", "空10", "(10)", "（10）"):
                with self.subTest(lang=lang, label=label):
                    data = dict(language=lang, template=f'print("upper", upper) {comment} {label}',
                                answers={"⑩": "upper"}, references={"填空题⑩": "lower"})
                    fill = parse_photo_fill(json.dumps(data))
                    self.assertEqual(fill.template, f'print("upper", {marker})')
                    self.assertEqual(fill.references, {10: "lower"})
        for text in ('printf("upper // 填空题①");', 'uppercase++; // 空1', 'upper += upper; // (1)',
                     'printf("upper"); // 填空1', '/* upper // 空1\n */', 'lower++; // 空1'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_photo_fill(json.dumps(dict(language="c", template=text, answers={"①": "upper"})))
        data = dict(language="python", template="x = 0 # 填空题①", answers={"①": 0}, uncertain=["①"])
        fill = parse_photo_fill(json.dumps(data))
        self.assertEqual(fill.uncertain, {1})
        self.assertFalse(fill.answers)
        with self.assertRaises(ValueError):
            parse_photo_fill(json.dumps(dict(language="python", template="x = n // 2", answers={"2": "n"})))
        data = dict(language="c", template="i++ // 空4", answers={"④": "i++"}, version=2,
                    visible_ids=["④"], anchors={"④": {"text": "j++ // 空4"}})
        self.assertEqual(parse_photo_fill(json.dumps(data)).uncertain, {4})

    def test_max_photo_preserves_slot_order_and_printf_newline(self):
        from app.services.c_sandbox import run_c_sandbox
        from app.services.photo_fill import extract_photo_fill, verify_photo_fill
        from app.services.python_sandbox import PythonTest

        template = r"""#include <stdio.h>
int main(void) {
    int a, b;
    scanf("%d%d", &a, &b);
    if (/*[1]*/) printf("%d\n", /*[2]*/);
    else if (/*[3]*/) printf("%d\n", /*[4]*/);
    else printf("/*[5]*/\n");
    return 0;
}"""
        code = r"""#include <stdio.h>
int main(void) {
    int a, b;
    scanf("%d%d", &a, &b);
    if (a > b) { printf("%d\n", a); }
    else if (a < b) { printf("%d\n", b); }
    else { printf("相等\n"); }
    return 0;
}"""

        def parse(fragment, value, solution=code):
            text = template.replace(r'"/*[5]*/\n"', fragment)
            refs = {1: "a < b", 2: "b", 3: "a > b", 4: "a", 5: value}
            data = dict(language="c", version=2, template=text, references=refs, answers={**refs, 2: "a"},
                        visible_ids=list(refs))
            data["anchors"] = {i: {"text": text.splitlines()[line]} for i, line in enumerate((4, 4, 5, 5, 6), 1)}
            reply = "[图片填空]" + json.dumps(data) + "\n[文件名: main.c]\n```c\n" + solution + "\n```"
            _, fill, detected = extract_photo_fill(reply)
            self.assertTrue(detected)
            self.assertIsNotNone(fill)
            return fill

        for fragment in (r'"/*[5]*/\n"', r'/*[5]*/\n', r'_________\n'):
            for value in ("相等", '"相等"', r"相等\n", r'"相等\n"', "相等\n"):
                with self.subTest(fragment=fragment, value=value):
                    fill = parse(fragment, value)
                    self.assertIsNone(fill.problem)
                    self.assertFalse(fill.uncertain)
                    self.assertEqual(fill.answers[5], r'"相等\n"')
                    self.assertEqual(fill.references[5], r'"相等\n"')
                    self.assertEqual(fill.answers[2], "a")
                    self.assertEqual(fill.references[2], "b")

        for changed in (code.replace("a > b", "a >= b"), code.replace("a > b", "a++ > b"),
                        code.replace("a > b", "a < b"), code.replace("a > b", "a > c"),
                        code.replace(", a);", ", b);"), code.replace("相等", "相 等"),
                        code.replace(r"相等\n", "相等"), code.replace("int a, b;", "int a = 0, b;")):
            with self.subTest(changed=changed):
                self.assertIn("骨架语句不一致", parse(r'"/*[5]*/\n"', "相等", changed).problem)

        if self.settings.c_sandbox_compiler.is_file():
            fill = parse(r"_________\n", '"相等"')
            test = PythonTest(cases=[dict(name=k, stdin=x, expected=y) for k, x, y in
                                     (("lt", "3 8", "8"), ("gt", "10 4", "10"), ("eq", "5 5", "相等"))])
            corrected, review = verify_photo_fill(self.settings, fill, test,
                lambda cases: run_c_sandbox(self.settings, code, "c", cases), "求两个整数较大值")
            self.assertEqual(corrected.status, "passed")
            self.assertEqual([(card["id"], card["attribution"]) for card in review.view["cards"]], [(2, "single")])

    def test_c_five_blank_photo_fill_and_missing_signal(self):
        """验证 5 空 C 题（含字符串参数空位）解析与归因，以及漏标检测生效。"""
        from app.services.fill_analysis import analyze_fill
        from app.services.photo_fill import extract_photo_fill, looks_like_missing_photo_fill

        template = (
            "#include <stdio.h>\n"
            "int main(void)\n"
            "{\n"
            "    int a, b;\n"
            '    scanf("%d%d", &a, &b);\n'
            "    if (/*[1]*/)\n"
            "    {\n"
            '        printf("%d\\n", /*[2]*/);\n'
            "    }\n"
            "    else if (/*[3]*/)\n"
            "    {\n"
            '        printf("%d\\n", /*[4]*/);\n'
            "    }\n"
            "    else\n"
            "    {\n"
            '        printf("/*[5]*/\\n");\n'
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        answers = {1: "a < b", 2: "a", 3: "a > b", 4: "a", 5: "相等"}
        references = {1: "a < b", 2: "b", 3: "a > b", 4: "a", 5: "相等"}
        payload = json.dumps({
            "version": 2,
            "language": "c",
            "template": template,
            "visible_ids": [1, 2, 3, 4, 5],
            "answers": {str(k): v for k, v in answers.items()},
            "uncertain": [],
            "references": {str(k): v for k, v in references.items()},
            "anchors": {
                "1": {"line": 6, "text": "    if (/*[1]*/)"},
                "2": {"line": 8, "text": '        printf("%d\\n", /*[2]*/);'},
                "3": {"line": 10, "text": "    else if (/*[3]*/)"},
                "4": {"line": 12, "text": '        printf("%d\\n", /*[4]*/);'},
                "5": {"line": 16, "text": '        printf("/*[5]*/\\n");'},
            },
        }, ensure_ascii=False)
        reply = (
            "[图片填空]" + payload + "\n[文件名: main.c]\n```c\n"
            "#include <stdio.h>\nint main(void)\n{\n    int a, b;\n"
            '    scanf("%d%d", &a, &b);\n    if (a < b)\n    {\n        printf("%d\\n", b);\n    }\n'
            '    else if (a > b)\n    {\n        printf("%d\\n", a);\n    }\n'
            '    else\n    {\n        printf("相等\\n");\n    }\n    return 0;\n}\n```'
        )
        _, fill, detected = extract_photo_fill(reply)
        self.assertTrue(detected)
        self.assertIsNotNone(fill)
        self.assertIsNone(fill.problem)
        self.assertEqual(fill.numbers, frozenset({1, 2, 3, 4, 5}))
        self.assertEqual(fill.answers[5], '"相等\\n"')

        from app.services.python_sandbox import PythonTest
        analysis = analyze_fill(
            self.settings,
            "c",
            fill.template,
            fill.answers,
            fill.references,
            PythonTest(cases=(
                {"name": "a小于b", "stdin": "3 8\n", "expected": "8\n"},
                {"name": "a大于b", "stdin": "10 4\n", "expected": "10\n"},
                {"name": "相等", "stdin": "5 5\n", "expected": "相等\n"},
            )),
        )
        self.assertEqual(analysis.report["status"], "mismatch")
        wrong_ids = [item["id"] for item in analysis.report["blanks"] if item["classification"] == "located"]
        self.assertEqual(wrong_ids, [2])
        self.assertTrue(any("2" in title or "2" in body for title, body in analysis.review))

        self.assertTrue(looks_like_missing_photo_fill("if (a < b) // 填 1\n", ""))
        self.assertTrue(looks_like_missing_photo_fill("题面 5 个空对应的是直接使用 else", ""))
        self.assertFalse(looks_like_missing_photo_fill("int main(void) { return 0; }", "请帮我写一个求和程序"))

        # 验证裸下划线模板与「填空1」等中文键名也能正常解析。
        bare_payload = json.dumps({
            "language": "c",
            "template": 'int main(void){ int a=1,b=2; if (_____) printf("%d", _____); return 0; }',
            "answers": {"填空1": "a < b", "第2空": "a"},
            "references": {"填空 1": "a < b", "空2": "b"},
        }, ensure_ascii=False)
        _, bare_fill, bare_detected = extract_photo_fill(f"[图片填空]{bare_payload}\n[文件名: main.c]\n```c\nint main(void){{ int a=1,b=2; if (a < b) printf(\"%d\", b); return 0; }}\n```")
        self.assertTrue(bare_detected)
        self.assertIsNotNone(bare_fill)
        self.assertEqual(bare_fill.numbers, frozenset({1, 2}))
        self.assertEqual(bare_fill.answers, {1: "a < b", 2: "a"})


    def test_minimal_change_strips_trailing_c_comment_but_keeps_string_slashes(self):
        from app.services.fill_presentation import _minimal_change
        self.assertEqual(
            _minimal_change("if(a[j] > a[j + 1])", "if(a[j] < a[j + 1]) // 降序"),
            "> → <",
        )
        self.assertIn("http://a", _minimal_change('printf("http://a");', 'printf("http://b");'))

    def test_review_integer_cases_recomputes_string_transform_and_sorted_even_idx(self):
        from app.services.photo_cases import review_integer_cases
        from app.services.python_sandbox import CaseSpec, PythonTest

        reply = '```visionsoul-cases\n[{"name":"c1","stdin":"aB3e\\n","expected":"提示: 转换结果: AB3E\\n数字个数: 1\\n元音个数: 3\\n"}]\n```'
        test = PythonTest(cases=[CaseSpec(name="c1", stdin="aB3e\n", expected="提示: 转换结果: AB3E\n数字个数: 1\n元音个数: 3\n")])
        _, fixed = review_integer_cases(reply, test, {"计算与统计口径": "小写字母转大写，统计数字与元音个数"})
        self.assertIn("元音个数: 2", fixed.cases[0].expected)

        reply2 = '```visionsoul-cases\n[{"name":"c2","stdin":"5\\n3 9 2 7 1\\n","expected":"提示: 排序后最小值: 1\\n排序后最大值: 9\\n排序后偶数下标元素之和: 6\\n"}]\n```'
        test2 = PythonTest(cases=[CaseSpec(name="c2", stdin="5\n3 9 2 7 1\n", expected="提示: 排序后最小值: 1\n排序后最大值: 9\n排序后偶数下标元素之和: 6\n")])
        _, fixed2 = review_integer_cases(reply2, test2, {"计算与统计口径": "先升序选择排序，再统计排序后偶数下标元素之和"})
        self.assertIn("排序后偶数下标元素之和: 13", fixed2.cases[0].expected)

    def test_raw_c_slots_accepts_anchor_subfragment_and_wraps_ref_shell(self):
        from app.services.photo_fill import parse_photo_fill
        payload = json.dumps({
            "version": 2,
            "language": "c",
            "raw_source": (
                "#include <stdio.h>\nint main(){int l=0,r=3,m;\n"
                "while(l < r) // 填空题①\n"
                "{\n"
                "    m = (l + r) / 2; // 填空题②\n"
                "    l++;\n}\nreturn 0;}\n"
            ),
            "visible_ids": [1, 2],
            "anchors": {
                "1": {"line": 3, "text": "l < r"},
                "2": {"line": 4, "text": "(l + r) / 2"},
            },
            "references": {"1": "l <= r", "2": "(l + r) / 2"},
            "uncertain": [],
        }, ensure_ascii=False)
        parsed = parse_photo_fill(payload)
        self.assertEqual(parsed.uncertain, frozenset())
        self.assertEqual(parsed.answers[1], "while(l < r)")
        self.assertEqual(parsed.references[1], "while(l <= r)")
        self.assertEqual(parsed.references[2], "m = (l + r) / 2;")

    def test_identical_answer_and_reference_not_located_on_outer_compile_error(self):
        from app.services.fill_analysis import analyze_fill
        from app.services.python_sandbox import CaseSpec, PythonTest
        # 空位外多了一个右花括号，导致 Clang 在空 [1] 处报语法错，但空 [1] 原答与参考完全一致，绝不能误判为 located
        template = "#include <stdio.h>\nint main(void) {\n}\n/*[1]*/\nreturn 0;\n"
        ans = {1: 'printf("ok\\n");'}
        refs = {1: 'printf("ok\\n");'}
        test = PythonTest(cases=[CaseSpec(name="c1", stdin="", expected="ok\n")])
        analysis = analyze_fill(self.settings, "c", template, ans, refs, test, "outer brace error")
        row = analysis.report["blanks"][0]
        self.assertNotEqual(row["classification"], "located")
        self.assertEqual(row["classification"], "candidate")


if __name__ == "__main__":
    unittest.main()
