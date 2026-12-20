import json
import unittest

from app.services.photo_fill import parse_photo_fill


class MixedVideoMarkers(unittest.TestCase):
    def setUp(self):
        self.data = dict(language="c", visible_ids=[1,2,3,4,5], uncertain=[],
            template="""int main() {
    int n, i, tmp, even_cnt = 0, a[50];
    scanf("%d", &n);
    for (i = 0; i < n; i++) {
        scanf("%d", &a[i]);
        /*[1]*/
        /*[2]*/
    }
    /*[3]*/
        tmp = a[i];
        a[i] = /*[4]*/;
        a[n - 1 - i] = tmp;
    }
    return 0;
}""",
            answers={"1":"if (a[i] % 2 == 0)", "2":"even_cnt += a[i];",
                     "3":"for (i = 0; i < n / 2; i++) {", "4":"a[n - i]", "5":"a[n - 1 - i] = tmp;"})
        self.data["references"] = dict(self.data["answers"], **{"2":"even_cnt++;", "4":"a[n - 1 - i]"})

    def test_restore_only_video(self):
        payload = json.dumps(self.data)
        with self.assertRaisesRegex(ValueError, "片段编号与模板不符"):
            parse_photo_fill(payload)
        fill = parse_photo_fill(payload, video=True)
        self.assertEqual(fill.numbers, {1,2,3,4,5})
        self.assertEqual(fill.answers[5], self.data["answers"]["5"])
        self.assertFalse(fill.problem)

    def test_ambiguous_or_out_of_order(self):
        line = self.data["answers"]["5"]
        template = self.data["template"]
        for changed in (template.replace(line, line + line), line + template.replace(line, ""),
                        template.replace(line, "// " + line)):
            self.data["template"] = changed
            with self.assertRaises(ValueError):
                parse_photo_fill(json.dumps(self.data), video=True)
