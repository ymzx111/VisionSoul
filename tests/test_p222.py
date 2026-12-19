import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageDraw

from app.core.config import Settings
from app.services.images import numbered_comment_rows
from app.services.array_review import review_boundary_cases
from app.services.c_sandbox import run_c_sandbox
from app.services.photo_fill import (check_comment_rows, parse_photo_fill,
                                     same_c_video_program, verify_photo_fill)
from app.services.python_sandbox import PythonTest, run_python_sandbox


class ReliabilityTests(unittest.TestCase):
    def test_slanted_comment_column_requires_matching_row_count(self):
        path = Path(self.enterContext(TemporaryDirectory()))/"rows.png"
        image = Image.new("RGB", (1000, 440), "white")
        draw = ImageDraw.Draw(image)
        for row in range(1, 11):
            y = row * 38
            draw.rectangle((45, y, 55, y+16), fill="gray")
            if row in (2, 5, 8, 9):
                draw.rectangle((600, y, 710, y+16), fill="green")
        image.rotate(1.5, fillcolor="white").save(path)
        with patch("app.services.images.find_image", return_value=(path, "png")):
            self.assertEqual(numbered_comment_rows("id", None, 4, 10), [2, 5, 8, 9])
            self.assertIsNone(numbered_comment_rows("id", None, 5, 10))

    def test_end_probe_uses_known_index_and_never_changes_user_cases(self):
        fill = parse_photo_fill(json.dumps(dict(language="c", template="int main(){return /*[1]*/;}",
                                                answers={"1":"0"}, references={"1":"0"})))
        reply = "```visionsoul-cases\n[]\n```"
        test = PythonTest(cases=[dict(stdin="4 5\n2 5 8 11", expected="下标: 1\n",
                                      expected_source="model")])
        with patch("app.services.array_review.parse_task_checklist",
                   return_value={"计算与统计口径":"二分查找"}):
            _, result = review_boundary_cases(reply, test, fill)
            self.assertEqual(result.cases[-1].expected, "下标: 3\n")
            self.assertEqual(result.cases[-1].stdin.split()[1], "11")
            test.cases[0].expected_source = "user"
            self.assertEqual(review_boundary_cases(reply, test, fill), (reply, test))

    def test_label_conflict_cannot_grade_unmapped_edit(self):
        fill = parse_photo_fill(json.dumps(dict(language="c",
            template="int main(){\n/*[1]*/\n/*[2]*/\nint z=2;\n/*[3]*/\nreturn 0;\n}",
            answers={"1":"int x=0;", "2":"int y=1;", "3":"z++;"},
            references={"1":"int x=3;", "2":"int y=1;", "3":"z++;"})))
        with patch("app.services.images.numbered_comment_rows", return_value=[3,4,5]):
            self.assertTrue(check_comment_rows(fill, "img", None).blocked)

    def test_decimal_read_requires_valid_input(self):
        src = 'int main(){scanf("%d %d",&p,&q);return 0;}'
        guard = src.replace('scanf(', 'if(scanf(').replace('&q);', '&q)!=2)return 1;')
        for value, ok in [("4 6", True), ("4", False), ("4 a", False)]:
            test = PythonTest(cases=[dict(stdin=value, expected="")])
            self.assertEqual(same_c_video_program(src, guard, test), ok)

    def check_exercise(self, lang, template, old, new, samples, wrong):
        root = Path(self.enterContext(TemporaryDirectory()))
        settings = Settings(_env_file=None, mistake_profile="test", chat_database_path=root/"chat.sqlite3",
                            local_source_workspace=root/"workspace")
        self.assertEqual(settings.mistake_profile, "test")
        fill = parse_photo_fill(json.dumps(dict(language=lang, template=template,
            answers=dict(enumerate(old, 1)), references=dict(enumerate(new, 1)))))
        code = template
        for i, val in enumerate(new, 1):
            code = code.replace(f"/*[{i}]*/" if lang == "c" else f"___{i}___", val)
        test = PythonTest(cases=[dict(stdin=data, expected=out) for data,out in samples])
        reply = f"[文件名: main.{'c' if lang=='c' else 'py'}]\n```{lang}\n{code}\n```"
        runner = run_c_sandbox if lang == "c" else run_python_sandbox
        with patch("app.services.fill_analysis."+runner.__name__, wraps=runner) as run:
            corrected, review = verify_photo_fill(settings, fill, test,
                lambda t: run(settings, code, "c", t) if lang == "c" else run(settings, code, t),
                "", delivered_reply=reply)
            self.assertLessEqual(run.call_count, 5)
        self.assertEqual(corrected.status, "passed")
        self.assertEqual([x["id"] for x in review.view["evidence"]["blanks"]
                          if x["classification"] == "located"], wrong)

    def test_c_ticket_price(self):
        self.check_exercise("c", '#include <stdio.h>\nint main(){int n;scanf("%d",&n);'
            'int fee=/*[1]*/;if(n/*[2]*/8)fee/*[3]*/3;printf("%d",fee/*[4]*/n);return /*[5]*/;}',
            ["16",">","+=","+","0"], ["16",">=","-=","*","0"],
            [("8","104"),("2","32"),("12","156")], [2,3,4])

    def test_python_mileage(self):
        self.check_exercise("python", "distance = int(input())\nbase = ___1___\nif distance ___2___ 3:\n    base += (distance ___3___ 3) * ___4___\nprint(___5___)",
            ["9","<","+","2","base"], ["9",">","-","2","base"],
            [("2","9"),("6","15")], [2,3])

    def test_c_time_conversion(self):
        self.check_exercise("c", '#include <stdio.h>\nint main(){int t;scanf("%d",&t);'
            'int h=t/*[1]*/3600,m=t/*[2]*/60%60,s=t/*[3]*/60;printf("%d %d %d",h,m,/*[4]*/);return /*[5]*/;}',
            ["%","/","/","s","0"], ["/","/","%","s","0"],
            [("3671","1 1 11"),("60","0 1 0")], [1,3])
