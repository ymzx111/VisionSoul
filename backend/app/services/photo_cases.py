"""Add a discriminating stdin case and independently verify unambiguous model expectations."""
import calendar
import json
import math
import re

from app.services.python_sandbox import CaseSpec, MAX_CASES, PythonTest
from app.services.source_files import FENCE_BLOCK


_ORDER_OR_CONTENT_CONSTRAINT = re.compile(
    r"有序|升序|降序|递增|递减|至少|必须包含|只统计|去重|不同种|不同的字母|连续|位置|下标|首尾|"
    r"奇数|偶数|取模|加权|前缀|后缀|开头|结尾|相邻|不重复|子串|第[一二三0-9]+[个项位]|前[一二三0-9]+个"
)
_PROBLEM_SAMPLE_NAME = re.compile(r"原题样例|题面样例|标准样例|题目样例|用户样例")


def tag_case_sources(test: PythonTest, anchor: dict | None = None, task_text: str = "",
                     *, default_source: str = "model") -> PythonTest:
    """为每条用例标注原始预期与来源，区分用户/题面可信样例与模型自拟样例。"""
    if not test.cases:
        return test
    anchor = anchor or {}
    tagged: list[CaseSpec] = []
    for case in test.cases:
        source = case.expected_source
        if source is None:
            if default_source == "user":
                source = "user"
            elif _PROBLEM_SAMPLE_NAME.search(case.name or ""):
                source = "problem_sample"
            else:
                source = "model"
        raw = case.raw_expected if case.raw_expected is not None else case.expected
        tagged.append(case.model_copy(update={"expected_source": source, "raw_expected": raw}))
    return test.model_copy(update={"cases": tagged})


def _apply_verified_case(case: CaseSpec, computed: str, basis: str) -> CaseSpec:
    """按来源决定是否更新 expected：用户/题面可信样例永不覆盖，仅记录冲突供复核。"""
    source = case.expected_source or "model"
    raw = case.raw_expected if case.raw_expected is not None else case.expected
    same = (case.expected or "") == computed
    if source in {"user", "problem_sample"}:
        return case.model_copy(update={
            "raw_expected": raw,
            "expected_source": source,
            "verified_expected": computed,
            "verify_basis": basis,
            "conflict_status": "aligned" if same else "sample_conflict",
        })
    return case.model_copy(update={
        "expected": computed,
        "raw_expected": raw,
        "expected_source": "local_verified",
        "verified_expected": computed,
        "verify_basis": basis,
        "conflict_status": "aligned" if same else "corrected",
    })


def _serialize_cases_json(cases: list[CaseSpec]) -> str:
    """只把标准三字段写回 visionsoul-cases，避免把内部审计元数据暴露到聊天或缓存文本中。"""
    return json.dumps(
        [{"name": c.name, "stdin": c.stdin, "expected": c.expected} for c in cases],
        ensure_ascii=False,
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
                candidate = CaseSpec(
                    name="本地区分·大小写", stdin=stdin, expected=result,
                    raw_expected=result, expected_source="local_verified",
                    verified_expected=result, verify_basis="本地区分样例·大小写计数",
                    conflict_status="aligned",
                )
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
                candidate = CaseSpec(
                    name="本地区分·交换顺序", stdin=stdin, expected=case.expected,
                    raw_expected=case.expected, expected_source="local_verified",
                    verified_expected=case.expected, verify_basis="本地区分样例·交换顺序",
                    conflict_status="aligned",
                )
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

        cases.append(_apply_verified_case(case, expected(values), f"本地数组统计核算：整除{k}计数+求和+均值"))
        fractional |= bool(sum(values) % n)
        if n > 1 and min(values) < max(values):
            nums = values.copy()
            nums[nums.index(min(nums))] += 1
            exp_extra = expected(nums)
            extra = CaseSpec(
                name="本机核算·非整数平均值", stdin="\n".join(map(str, [n, *nums])) + "\n",
                expected=exp_extra, raw_expected=exp_extra, expected_source="local_verified",
                verified_expected=exp_extra, verify_basis="本地补充·非整数均值区分用例",
                conflict_status="aligned",
            )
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
        computed = f"{match[1]}{conv}{match[3]}{digits}{match[4]}{vowels}{match[5]}"
        cases.append(_apply_verified_case(case, computed, "本地字符串核算：大小写转换+数字/元音计数"))
    return cases or None


def _even_idx_order_mode(anchor: dict, expected_text: str) -> str | None:
    """明确区分原数组偶数下标之和与排序后偶数下标之和；顺序未指明时返回 None 停止自动改写。"""
    rule = str(anchor.get("计算与统计口径", ""))
    output = str(anchor.get("输出格式要求", ""))
    combined = f"{rule}\n{output}\n{expected_text}"
    explicit_original = bool(re.search(
        r"(?:原数组|原始数组|排序前|未排序(?:数组)?)[^，,。；;\n]{0,8}偶数下标|偶数下标[^，,。；;\n]{0,8}(?:原数组|原始数组|排序前)",
        combined,
    ))
    explicit_sorted = bool(re.search(
        r"(?:排序后|升序后|降序后|排完序后|排序完成后)[^，,。；;\n]{0,8}偶数下标|"
        r"(?:先|首先)[^，,。；;\n]{0,8}(?:升序|降序|排序)[，,、\s]*(?:再|然后|随后|接着)[^，,。；;\n]{0,8}偶数下标",
        combined,
    ))
    if explicit_original and explicit_sorted:
        return None
    if explicit_original:
        return "original"
    if explicit_sorted:
        return "sorted"
    return None


def _sorted_even_idx_cases(test, anchor):
    """Independently recompute array min/max + even-index sum only when array order is explicit."""
    rule = str(anchor.get("计算与统计口径", ""))
    if "偶数下标" not in rule or not re.search(r"升序|降序|排序", rule):
        return None
    if "降序" in rule and "升序" in rule:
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
        mode = _even_idx_order_mode(anchor, case.expected or "")
        if mode is None:
            return None
        n, *values = map(int, fields)
        if not 1 <= n <= 50 or len(values) != n:
            return None
        arr = sorted(values, reverse=desc)
        target_seq = arr if mode == "sorted" else values
        even_sum = sum(target_seq[0::2])
        computed = f"{match[1]}{min(arr)}{match[2]}{max(arr)}{match[3]}{even_sum}{match[4]}"
        basis = ("本地数组核算：排序副本偶数下标之和" if mode == "sorted"
                 else "本地数组核算：原数组偶数下标之和")
        cases.append(_apply_verified_case(case, computed, basis))
    return cases or None


def _leap_year_range_cases(test, anchor):
    """使用标准库 calendar.isleap 独立核算起止年份闭区间的闰年个数与总天数。"""
    rule = str(anchor.get("计算与统计口径", ""))
    inputs = str(anchor.get("输入来源与字段", ""))
    if "闰年" not in rule or not re.search(r"366|总天数|天数", rule):
        return None
    if not re.search(r"起止年份|两个年份|y1|start|范围|遍历", rule + inputs, re.I):
        return None
    if re.search(r"不含|开区间|半开", rule):
        return None
    pattern = re.compile(
        r"([^\n]*闰年(?:个数|数量|数)?[：:] *)\d+(\n[^\n]*总天数[：:] *)\d+(\n?)"
    )
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or len(fields) != 2 or not all(re.fullmatch(r"\d{1,4}", x) for x in fields):
            return None
        y1, y2 = int(fields[0]), int(fields[1])
        if not (1 <= y1 <= y2 <= 9999 and y2 - y1 <= 10000):
            return None
        leap_cnt = sum(1 for y in range(y1, y2 + 1) if calendar.isleap(y))
        total_days = (y2 - y1 + 1) * 365 + leap_cnt
        computed = f"{match[1]}{leap_cnt}{match[2]}{total_days}{match[3]}"
        cases.append(_apply_verified_case(case, computed, "本地日历核算：calendar.isleap 闭区间闰年与总天数"))
    return cases or None


def _score_stats_cases(test, anchor):
    """独立核算数组均值（两位小数）、高于/不低于均值人数与首个/末个最值下标。"""
    rule = str(anchor.get("计算与统计口径", ""))
    output = str(anchor.get("输出格式要求", ""))
    if not re.search(r"平均分|平均值|均值|avg", rule, re.I):
        return None
    if not re.search(r"(?:高于|大于|不低于|大于等于)(?:平均|均值|avg)", rule, re.I):
        return None
    if not re.search(r"(?:最高分|最大(?:成绩|值|元素)?|最低分|最小(?:成绩|值|元素)?)下标", rule + output):
        return None
    if re.search(r"去重|排序后|加权|中位数|及格", rule):
        return None
    strict = not bool(re.search(r"不低于|大于等于|>=", rule))
    want_last = bool(re.search(r"最后一个|末个|最后一次", rule))
    want_min = bool(re.search(r"最低分下标|最小(?:成绩|值|元素)?下标", rule + output))
    one_based = bool(re.search(r"从\s*1\s*开始|1\s*起|第几个", rule + output))
    pattern = re.compile(
        r"([^\n]*平均(?:分|值)?[：:] *)-?\d+\.\d\d"
        r"(\n[^\n]*(?:高于|大于|不低于)平均(?:分|值)?(?:人数|个数|数量)?[：:] *)\d+"
        r"(\n[^\n]*(?:最高分|最大值?|最低分|最小值?)下标[：:] *)\d+(\n?)"
    )
    cases = []
    fractional = False
    extra = None
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or not fields or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not 1 <= n <= 200 or len(values) != n:
            return None

        def compute(nums):
            avg = sum(nums) / len(nums)
            cnt = sum((x > avg) if strict else (x >= avg) for x in nums)
            target = min(nums) if want_min else max(nums)
            idx = (len(nums) - 1 - nums[::-1].index(target)) if want_last else nums.index(target)
            if one_based:
                idx += 1
            return f"{match[1]}{avg:.2f}{match[2]}{cnt}{match[3]}{idx}{match[4]}"

        cases.append(_apply_verified_case(case, compute(values), "本地数组统计核算：浮点均值+阈值计数+最值下标"))
        fractional |= bool(sum(values) % n)
        if n > 1 and extra is None:
            nums = values.copy()
            nums[0] += 1
            if sum(nums) % n != 0:
                exp_extra = compute(nums)
                extra = CaseSpec(
                    name="本机核算·非整数均值",
                    stdin="\n".join(map(str, [n, *nums])) + "\n",
                    expected=exp_extra, raw_expected=exp_extra, expected_source="local_verified",
                    verified_expected=exp_extra, verify_basis="本地补充·非整数均值区分用例",
                    conflict_status="aligned",
                )
    if extra and not fractional and len(cases) < MAX_CASES:
        cases.append(extra)
    return cases or None


def _matrix_row_stat_cases(test, anchor):
    """独立核算二维矩阵各行最值之和与全局最值（支持全负行）。"""
    rule = str(anchor.get("计算与统计口径", ""))
    inputs = str(anchor.get("输入来源与字段", ""))
    if not re.search(r"行.*列|矩阵|二维", rule + inputs):
        return None
    row_max = bool(re.search(r"(?:各行|每行)[^，,。；;\n]{0,4}最大值", rule))
    row_min = bool(re.search(r"(?:各行|每行)[^，,。；;\n]{0,4}最小值", rule))
    if row_max == row_min or not re.search(r"累加|之和|求和|总和|row_sum", rule):
        return None
    glob_min = bool(re.search(r"(?:全局|整个?矩阵|整体|所有元素)[^，,。；;\n]{0,4}最小值|minv", rule))
    glob_max = bool(re.search(r"(?:全局|整个?矩阵|整体|所有元素)[^，,。；;\n]{0,4}最大值|maxv", rule))
    if glob_min == glob_max:
        return None
    pattern = re.compile(
        r"([^\n]*(?:每行|各行)(?:最大值|最小值)之和[：:] *)-?\d+"
        r"(\n[^\n]*(?:矩阵|全局)(?:最小值|最大值)[：:] *)-?\d+(\n?)"
    )
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or len(fields) < 3 or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        r, c, *vals = map(int, fields)
        if not (1 <= r <= 50 and 1 <= c <= 50 and len(vals) == r * c):
            return None
        rows = [vals[i * c:(i + 1) * c] for i in range(r)]
        row_stat_sum = sum((max(row) if row_max else min(row)) for row in rows)
        global_ext = min(vals) if glob_min else max(vals)
        computed = f"{match[1]}{row_stat_sum}{match[2]}{global_ext}{match[3]}"
        cases.append(_apply_verified_case(case, computed, "本地矩阵核算：按行取最值之和+全局最值"))
    return cases or None


def _matrix_diag_cases(test, anchor):
    """独立核算 n×n 方阵主对角线之和、副对角线之和及奇数阶中心去重总和。"""
    rule = str(anchor.get("计算与统计口径", "")) + " " + str(anchor.get("输出格式要求", ""))
    if "主对角线" not in rule or "副对角线" not in rule:
        return None
    pattern = re.compile(
        r"([^\n]*主对角线之和[：:] *)-?\d+"
        r"(\n[^\n]*副对角线之和[：:] *)-?\d+"
        r"(\n[^\n]*(?:去重)?总和[：:] *)-?\d+(\n?)"
    )
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or len(fields) < 2 or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *vals = map(int, fields)
        if not (1 <= n <= 50 and len(vals) == n * n):
            return None
        grid = [vals[i * n:(i + 1) * n] for i in range(n)]
        main_s = sum(grid[i][i] for i in range(n))
        sub_s = sum(grid[i][n - 1 - i] for i in range(n))
        total = main_s + sub_s - (grid[n // 2][n // 2] if n % 2 == 1 else 0)
        computed = f"{match[1]}{main_s}{match[2]}{sub_s}{match[3]}{total}{match[4]}"
        cases.append(_apply_verified_case(case, computed, "本地矩阵核算：方阵主副对角线与去重总和"))
    return cases or None


def _array_search_cases(test, anchor):
    """独立核算有序/普通数组查找目标值下标（未找到输出 -1）。"""
    rule = str(anchor.get("计算与统计口径", ""))
    inputs = str(anchor.get("输入来源与字段", ""))
    if not re.search(r"查找|二分", rule) or "下标" not in rule or "-1" not in rule:
        return None
    if not re.search(r"数组|key|目标", inputs + rule, re.I):
        return None
    pattern = re.compile(r"([^\n]*目标下标[：:] *)-?\d+(\n?)")
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or len(fields) < 3 or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n = int(fields[0])
        if not (1 <= n <= 200 and len(fields) == n + 2):
            return None
        arr = [int(x) for x in fields[1:1 + n]]
        key = int(fields[-1])
        # 若存在重复元素则下标不唯一，保守跳过不擅自覆盖
        if arr.count(key) > 1:
            return None
        pos = arr.index(key) if key in arr else -1
        computed = f"{match[1]}{pos}{match[2]}"
        cases.append(_apply_verified_case(case, computed, "本地数组核算：目标值查找下标"))
    return cases or None


def review_integer_cases(reply, test, anchor):
    """Recompute only model-generated cases before running either program; never overwrite trusted samples."""
    if not test.cases or test.approved_file:
        return reply, test
    block = next((b for b in FENCE_BLOCK.finditer(reply) if b["language"] == "visionsoul-cases"), None)
    if not block:
        return reply, test
    tagged = tag_case_sources(test, anchor)
    builders = (
        _array_statistics_cases,
        _string_transform_cases,
        _sorted_even_idx_cases,
        _leap_year_range_cases,
        _score_stats_cases,
        _matrix_row_stat_cases,
        _matrix_diag_cases,
        _array_search_cases,
    )
    for builder in builders:
        if stats := builder(tagged, anchor):
            payload = _serialize_cases_json(stats)
            return (reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):],
                    tagged.model_copy(update={"cases": stats}))
    if not (spec := _integer_oracle(anchor)):
        return reply, test
    shape, operation = spec
    cases = []
    for case in tagged.cases:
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
                if values[0] != len(values) - 1 or len(values) < 2:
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
        updated = _apply_verified_case(case, expected, f"本地单值整数核算：{operation.__name__}")
        if updated.expected != case.expected and updated.expected_source == "local_verified":
            updated = updated.model_copy(update={"name": ("本机核算·" + (case.name or "整数结果"))[:40]})
        cases.append(updated)
    if all(a.expected == b.expected for a, b in zip(cases, test.cases)):
        return reply, test.model_copy(update={"cases": cases})
    payload = _serialize_cases_json(cases)
    return (reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):],
            test.model_copy(update={"cases": cases}))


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
