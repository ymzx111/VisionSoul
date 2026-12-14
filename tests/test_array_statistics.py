"""Offline checks for the three-line C array self-test contract."""
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.array_review import review_array_reply
from app.services.local_ide import split_model_cases

CODE = r'''#include <stdio.h>
int main(void) {
    int a[50], n;
    scanf("%d", &n);
    for (int i=0; i<n; i++) scanf("%d", &a[i]);
    printf("%d\n", 0);
    printf("%d\n", 0);
    printf("%d\n", 0);
}'''
RULE = "总和累加全部元素；最大值为全部元素中最大值；偶数个数按余0计数"
OUTPUT = "控制台逐行输出总和、最大值、偶数个数，各占一行"


def check(stdin, expected, rule=RULE, output=OUTPUT, code=CODE):
    task = {"输入来源与字段":"标准输入，先n(整数)，再n个整数", "字段分隔符":"空白",
            "输入样例结构":"题干：第一行n，第二行n个整数", "异常与边界规则":"1<=n<=50",
            "计算与统计口径":rule, "输出格式要求":output}
    payload = json.dumps([dict(name="sample", stdin=stdin, expected=expected)])
    reply = ("[题意核对]" + json.dumps(task, ensure_ascii=False) + "\n[文件名: main.c]\n```c\n" +
             code + "\n```\n```visionsoul-cases\n" + payload + "\n```")
    _, test = split_model_cases(reply)
    assert len(test.cases) == 1
    result = review_array_reply(reply, test, SimpleNamespace(language="c", template=code))
    return (reply, test), result


class ArrayStatsTests(unittest.TestCase):
    def test_recompute_without_trusting_program_or_model(self):
        for stdin, expected, answer, kwargs in [
            ("5\n-3 0 8 2 8", "15\n8\n3\n", "15\n8\n4\n",
             dict(rule="总和累加、最大值为最大值、偶数为余数0的个数",
                  output="控制台三行，依次为total、max、even，各带换行")),
            ("5\n3 -2 8 8 0", "17\n8\n3", "17\n8\n4\n", {}),
            ("1\n-8", "0\n0\n0", "-8\n-8\n1\n", {}),
            ("3\n-9 -7 -1", "0\n0\n1", "-17\n-1\n0\n", {}),
        ]:
            with self.subTest(stdin=stdin):
                (_, original), (reply, test) = check(stdin, expected, **kwargs)
                self.assertEqual(original.cases[0].expected, expected)
                self.assertEqual(test.cases[0].expected, answer)
                self.assertIn(CODE, reply)
                self.assertEqual(split_model_cases(reply)[1].cases, test.cases)

    def test_skip_ambiguous_or_unsafe_cases(self):
        for options in (dict(rule="正数总和、最大值、偶数个数"), dict(rule="去重后总和、最大值、偶数个数"),
                        dict(output="逐行输出最大值、总和、偶数个数"),
                        dict(code=CODE.replace("%d", "%04d")), dict(code=CODE.replace("[50]", "[2]"))):
            old, new = check("3\n2 2 0", "0\n0\n0", **options)
            self.assertEqual(old, new)
        for stdin, expected in [("2 2 0", "2\n2\n2"), ("2 1", "0\n0\n0"), ("0", "0\n0\n0"),
                                ("3 999999999 999999999 999999999", "0\n0\n0"), ("1 0", "0")]:
            old, new = check(stdin, expected)
            self.assertEqual(old, new)
