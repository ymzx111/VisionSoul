"""Add a discriminating stdin case only for recognized, independently checkable tasks."""
import re

from app.services.python_sandbox import CaseSpec, MAX_CASES, PythonTest


_ORDER_OR_CONTENT_CONSTRAINT = re.compile(
    r"有序|升序|降序|递增|递减|至少|必须包含|只统计|去重|不同种|不同的字母|连续|位置|下标|首尾|"
    r"奇数|偶数|取模|加权|前缀|后缀|开头|结尾|相邻|不重复|子串|第[一二三0-9]+[个项位]|前[一二三0-9]+个"
)


def _letter_case(cases: list[CaseSpec], output: str) -> CaseSpec | None:
    candidate = None
    for case in cases:
        line = case.stdin.rstrip("\r\n")
        if not line.isascii() or not line.isprintable() or case.stdin[len(line):] not in ("", "\n", "\r\n"):
            return None
        upper = sum(c.isupper() for c in line)
        lower = sum(c.islower() for c in line)
        if upper != lower:
            return None
        expected = case.expected or ""
        match = re.fullmatch(r"\s*(upper|lower|[大小]写(?:字母)?(?:个数|数量)?)?\s*[:：=]?\s*(\d+)"
                             r"[\s,，]+(upper|lower|[大小]写(?:字母)?(?:个数|数量)?)?\s*[:：=]?\s*(\d+)\s*",
                             expected, re.I)
        if not match or (match[2], match[4]) != (str(upper), str(lower)):
            return None
        labels = [match[1], match[3]]
        if not any(labels):
            labels = re.findall("大写|小写|upper|lower", output, re.I)
        order = [label.lower().startswith(("upper", "大写")) for label in labels if label]
        if sorted(order) != [False, True]:
            return None
        if lower:
            stdin = re.sub("[a-z]", lambda m: m[0].upper(), case.stdin, count=1)
            counts = {True: upper + 1, False: lower - 1}
            result = (expected[:match.start(2)] + str(counts[order[0]]) + expected[match.end(2):match.start(4)]
                      + str(counts[order[1]]) + expected[match.end(4):])
            if len(result) <= 4096:
                candidate = CaseSpec(name="本地区分·大小写", stdin=stdin, expected=result)
    return candidate


def _reverse_case(cases: list[CaseSpec], operation, pair: bool) -> CaseSpec | None:
    candidate = None
    orders = set()
    for case in cases:
        if not re.fullmatch(r"\s*-?[0-9]{1,9}(?:\s+-?[0-9]{1,9})+\s*", case.stdin):
            return None
        values = list(map(int, case.stdin.split()))
        if (pair and len(values) != 2) or (not pair and values[0] != len(values) - 1):
            return None
        items = values if pair else values[1:]
        if str(operation(items)) != (case.expected or "").strip():
            return None
        if items[0] != items[-1]:
            orders.add(items[0] < items[-1])
            if pair and len(orders) == 2:
                return None
            prefix = "" if pair else re.match(r"\s*\d+", case.stdin)[0]
            tail = case.stdin[len(prefix):]
            new = iter(reversed(tail.split()))
            stdin = prefix + re.sub(r"-?\d+", lambda _: next(new), tail)
            if stdin.split() not in [c.stdin.split() for c in cases]:
                candidate = CaseSpec(name="本地区分·交换顺序", stdin=stdin, expected=case.expected)
    return candidate


def enrich_photo_cases(test: PythonTest, anchor: dict) -> PythonTest:
    if not test.cases or test.approved_file or len(test.cases) >= MAX_CASES:
        return test
    rule = anchor.get("计算与统计口径", "")
    inputs = anchor.get("输入来源与字段", "")
    output = anchor.get("输出格式要求", "")
    if _ORDER_OR_CONTENT_CONSTRAINT.search("\n".join(str(x) for x in anchor.values())):
        return test
    extra = None
    if re.search("大小写|大写.*小写|小写.*大写", rule) and re.search("统计|数量|个数|计数", rule):
        extra = _letter_case(test.cases, output)
    else:
        pair = bool(re.search("(?<![0-9])[两二2]个整数", inputs))
        if pair or ("数组" in inputs + rule and re.search(r"\b[nN]\b|[nN]个|元素个数", inputs)):
            operations = [op for pattern, op in (("最大值|较大者|较大值|较大的数", max),
                          ("最小值|较小者|较小值|较小的数", min), ("求和|所有元素的和|元素之和", sum))
                          if re.search(pattern, rule)]
            if len(operations) == 1:
                extra = _reverse_case(test.cases, operations[0], pair)
    return test.model_copy(update={"cases": [*test.cases, extra]}) if extra else test
