"""Add a discriminating stdin case only for recognized, independently checkable tasks."""
import json
import math
import re

from app.services.python_sandbox import CaseSpec, MAX_CASES, PythonTest
from app.services.source_files import FENCE_BLOCK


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


def _integer_oracle(anchor):
    """Require an unambiguous single-result contract, not a keyword in the solution."""
    def field(name):
        return re.sub(r"\s+", "", str(anchor.get(name, ""))).strip("。")

    rule, inputs, output = map(field, ("计算与统计口径", "输入来源与字段", "输出格式要求"))
    if re.search(r"取模|取余|进制转换|去重|绝对值|分组|多组|多行测试|补零|溢出|指定宽度|过滤", str(anchor)):
        return
    factorial = re.fullmatch(r"(?:用?递归)?(?:求|计算|输出)?(?:整数)?[nN]的?阶乘(?:[nN]!)?", rule)
    if factorial:
        output = output.replace("阶乘结果", "整数结果")
    if not re.fullmatch(r"(?:屏幕|标准输出)?(?:仅|只)?(?:输出|打印)?(?:一个|单个|(?:唯一)?一行)?"
                        r"(?:十进制)?整数(?:结果)?(?:并换行|换行)?", output):
        return
    if factorial:
        if re.search(r"[nN]", inputs) and not re.search("数组|多个|序列", inputs):
            return "single", math.factorial
        return
    pair = re.search(r"(?<!\d)[两二2]个整数", inputs)
    array = "数组" in inputs + rule and re.search(r"[nN]个整数|数组长度[nN]|元素个数[nN]", inputs)
    if bool(pair) == bool(array):
        return
    for pattern, operation in (("最大值|较大值|较大者", max), ("最小值|较小值|较小者", min),
                               ("和|之和|求和", sum), ("最大公约数", math.gcd)):
        if re.fullmatch(r"(?:求|计算|输出)?(?:两个整数|数组|数组元素|所有元素|元素)?的?(?:" + pattern + ")", rule):
            if operation is math.gcd and not pair:
                return
            return ("pair" if pair else "array"), operation


def _array_statistics_cases(test, anchor):
    """Check a count/sum/mean contract independently of the submitted code."""
    rule = str(anchor.get("计算与统计口径", ""))
    divisor = re.search(r"%\s*([1-9]\d{0,3})\s*==\s*0|被\s*([1-9]\d{0,3})\s*整除", rule)
    if (not divisor or not re.search("平均|avg", rule) or not re.search("sum|总和|元素之和", rule)
            or _ORDER_OR_CONTENT_CONSTRAINT.search(str(anchor))):
        return None
    k = int(divisor[1] or divisor[2])
    pattern = re.compile(r"([^\d\n]*\d+[^\d\n]*\n能被\s*" + str(k) +
                         r"\s*整除的个数为[：:] *)\d+(\n总和为[：:] *)-?\d+(\n平均值为[：:] *)-?\d+\.\d\d(\n?)")
    cases = []
    fractional = False
    extra = None
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or not fields or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not 1 <= n <= 50 or len(values) != n or str(n) not in match[1].split("\n")[0]:
            return None

        def expected(nums):
            return (f"{match[1]}{sum(x % k == 0 for x in nums)}{match[2]}{sum(nums)}"
                    f"{match[3]}{sum(nums)/n:.2f}{match[4]}")

        cases.append(case.model_copy(update={"expected": expected(values)}))
        fractional |= bool(sum(values) % n)
        if n > 1 and min(values) < max(values):
            nums = values.copy()
            nums[nums.index(min(nums))] += 1
            extra = CaseSpec(name="本机核算·非整数平均值", stdin="\n".join(map(str, [n, *nums])) + "\n",
                             expected=expected(nums))
    if extra and not fractional and len(cases) < MAX_CASES:
        cases.append(extra)
    return cases


def _string_transform_cases(test, anchor):
    """Independently recompute upper/lower conversion + digit & vowel count contracts."""
    rule = str(anchor.get("计算与统计口径", "")) + " " + str(anchor.get("异常与边界规则", ""))
    to_upper = bool(re.search(r"小写.{0,6}转.{0,4}大写", rule))
    to_lower = bool(re.search(r"大写.{0,6}转.{0,4}小写", rule))
    if to_upper == to_lower or "数字" not in rule or "元音" not in rule:
        return None
    pattern = re.compile(
        r"([^\n]*转换结果[：:] *)([^\r\n]+)(\n[^\n]*数字个数[：:] *)\d+(\n[^\n]*元音个数[：:] *)\d+(\n?)"
    )
    cases = []
    for case in test.cases:
        s = case.stdin.strip()
        match = pattern.fullmatch(case.expected or "")
        if not s or any(ch.isspace() for ch in s) or not s.isascii() or not match:
            return None
        conv = s.upper() if to_upper else s.lower()
        digits = sum("0" <= ch <= "9" for ch in conv)
        vowels = sum(ch.upper() in "AEIOU" for ch in conv)
        expected = f"{match[1]}{conv}{match[3]}{digits}{match[4]}{vowels}{match[5]}"
        cases.append(case.model_copy(update={"expected": expected}))
    return cases or None


def _sorted_even_idx_cases(test, anchor):
    """Independently recompute sorted array min/max + even-index sum contracts."""
    rule = str(anchor.get("计算与统计口径", ""))
    if "偶数下标" not in rule or not re.search(r"升序|降序", rule):
        return None
    desc = "降序" in rule and "升序" not in rule
    pattern = re.compile(
        r"([^\n]*最小值[：:] *)-?\d+(\n[^\n]*最大值[：:] *)-?\d+(\n[^\n]*偶数下标[^\n]*[：:] *)-?\d+(\n?)"
    )
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or not fields or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not 1 <= n <= 50 or len(values) != n:
            return None
        arr = sorted(values, reverse=desc)
        even_sum = sum(arr[0::2])
        expected = f"{match[1]}{min(arr)}{match[2]}{max(arr)}{match[3]}{even_sum}{match[4]}"
        cases.append(case.model_copy(update={"expected": expected}))
    return cases or None


def review_integer_cases(reply, test, anchor):
    """Recompute only model-generated integer cases before running either program."""
    if not test.cases or test.approved_file:
        return reply, test
    block = next((b for b in FENCE_BLOCK.finditer(reply) if b["language"] == "visionsoul-cases"), None)
    if not block:
        return reply, test
    for builder in (_array_statistics_cases, _string_transform_cases, _sorted_even_idx_cases):
        if stats := builder(test, anchor):
            payload = json.dumps([c.model_dump() for c in stats], ensure_ascii=False)
            return (reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):],
                    test.model_copy(update={"cases": stats}))
    if not (spec := _integer_oracle(anchor)):
        return reply, test
    shape, operation = spec
    cases = []
    for case in test.cases:
        fields = case.stdin.split()
        if (not fields or not all(re.fullmatch(r"-?[0-9]{1,9}", x) for x in fields)
                or not re.fullmatch(r"\s*-?(?:0|[1-9][0-9]*)\s*", case.expected or "")):
            return reply, test
        values = list(map(int, fields))
        if shape == "single":
            if len(values) != 1 or not 0 <= values[0] <= 12:
                return reply, test
            result = operation(values[0])
        else:
            if shape == "array":
                if values[0] != len(values)-1 or len(values) < 2:
                    return reply, test
                values = values[1:]
            elif len(values) != 2:
                return reply, test
            if operation is math.gcd and min(values) <= 0:
                return reply, test
            result = operation(*values) if operation is math.gcd else operation(values)
        if not -(2**31) <= result < 2**31:
            return reply, test
        expected = re.sub(r"-?[0-9]+", str(result), case.expected)
        if len(expected) > 4096:
            return reply, test
        if expected != case.expected:
            case = case.model_copy(update={"expected":expected, "name":("本机核算·" + (case.name or "整数结果"))[:40]})
        cases.append(case)
    if cases == test.cases:
        return reply, test
    payload = json.dumps([c.model_dump() for c in cases], ensure_ascii=False)
    return (reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):],
            test.model_copy(update={"cases":cases}))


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
