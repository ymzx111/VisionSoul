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


def _parse_list_metric(label: str, rule: str):
    """从单行输出标签与题意规则中无歧义地解析整数序列的统计指标；无法唯一确定则返回 None。"""
    clean = re.sub(r"\s+", "", label)
    if not clean or re.search(r"下标|位置|平均|均值|排序|去重|逆序|第[一二三0-9]+|前[一二三0-9]+|绝对值", clean):
        return None
    # Match a complete single predicate, never a substring of a compound label.
    if not re.fullmatch(
        r"(?:(?:严格大于|大于等于|不小于|小于等于|不大于|大于|超过|高于|小于|低于)-?\d{1,6}"
        r"|[1-9]\d{0,3}的倍数|能?被[1-9]\d{0,3}整除|奇数|偶数|正数|负数)"
        r"(?:的)?(?:元素|整数|数)?(?:个数|数量|总数|人数|次数|之和|总和|求和|累加和?|的和|和)"
        r"|最大值|最大元素|最大数|最小值|最小元素|最小数|总和|元素总和|数组总和|所有元素之和|元素之和|之和|和", clean):
        return None
    if re.search(r"且|同时满足|或者|或|并且|&&|\|\||排除|不包括|不包含|不含\s*0|不计入|非负|非正|正倍数|不能|不是|除外|忽略|范围|区间|绝对值|只取|仅取|前\d+|后\d+", rule):
        return None
    is_sum = bool(re.search(r"之和|总和|求和|累加和?|的和|和$", clean))
    is_cnt = bool(re.search(r"个数|数量|总数|人数|次数|有几个", clean))
    if is_sum and is_cnt:
        return None
    if not is_sum and not is_cnt:
        if re.fullmatch(r"(?:最大值|最大元素|最大数)", clean):
            return ("max", max)
        if re.fullmatch(r"(?:最小值|最小元素|最小数)", clean):
            return ("min", min)
        return None

    if re.search(r"不能被|非倍数|不为|不等于|除去|不得|排在|不满足|不可|并为|不超过|不低于|不高于|非零|不大于零|大于0的|正整数中|正偶数|负偶数|正奇数|负奇数", rule):
        return None
    # 1. 阈值比较：大于/大于等于/小于/小于等于 T
    cmp_m = re.search(r"(严格大于|大于等于|不小于|小于等于|不大于|大于|超过|高于|小于|低于)(-?\d{1,6})", clean)
    if cmp_m:
        op_txt, t_val = cmp_m[1], int(cmp_m[2])
        if op_txt in {"大于等于", "不小于"}:
            if re.search(rf"严格大于\s*{t_val}|不含\s*{t_val}|不包含\s*{t_val}", rule):
                return None
            pred = lambda x, t=t_val: x >= t
        elif op_txt in {"大于", "严格大于", "超过", "高于"}:
            if re.search(rf"(?:大于等于|不小于|>=)\s*{t_val}|(?<!不)含\s*{t_val}", rule):
                return None
            pred = lambda x, t=t_val: x > t
        elif op_txt in {"小于等于", "不大于"}:
            if re.search(rf"严格小于\s*{t_val}|不含\s*{t_val}", rule):
                return None
            pred = lambda x, t=t_val: x <= t
        else:
            if re.search(rf"(?:小于等于|不大于|<=)\s*{t_val}|(?<!不)含\s*{t_val}", rule):
                return None
            pred = lambda x, t=t_val: x < t
        return (f"cmp_{op_txt}_{t_val}", (lambda nums, p=pred: sum(x for x in nums if p(x))) if is_sum else (lambda nums, p=pred: sum(1 for x in nums if p(x))))

    # 2. 倍数 / 整除：k 的倍数、能被 k 整除
    div_m = re.search(r"([1-9]\d{0,3})的倍数|能?被([1-9]\d{0,3})整除", clean)
    if div_m:
        k = int(div_m[1] or div_m[2])
        if re.search(r"不含\s*0|排除\s*0|正倍数|大于\s*0", rule) and not re.search(r"包含.{0,4}0|含.{0,4}0|余数为0|%\s*" + str(k) + r"\s*==\s*0", rule):
            return None
        return (f"div_{k}", (lambda nums, d=k: sum(x for x in nums if x % d == 0)) if is_sum else (lambda nums, d=k: sum(1 for x in nums if x % d == 0)))

    # 3. 奇偶 / 正负 / 全部总和
    if "偶数" in clean and "奇数" not in clean:
        return ("even", (lambda nums: sum(x for x in nums if x % 2 == 0)) if is_sum else (lambda nums: sum(1 for x in nums if x % 2 == 0)))
    if "奇数" in clean and "偶数" not in clean:
        return ("odd", (lambda nums: sum(x for x in nums if x % 2 != 0)) if is_sum else (lambda nums: sum(1 for x in nums if x % 2 != 0)))
    if "正数" in clean and "非正" not in clean and "负数" not in clean:
        if re.search(r"正数.{0,4}(?:包含|含)\s*0|>=\s*0", rule):
            return None
        return ("pos", (lambda nums: sum(x for x in nums if x > 0)) if is_sum else (lambda nums: sum(1 for x in nums if x > 0)))
    if "负数" in clean and "非负" not in clean and "正数" not in clean:
        if re.search(r"负数.{0,4}(?:包含|含)\s*0|<=\s*0", rule):
            return None
        return ("neg", (lambda nums: sum(x for x in nums if x < 0)) if is_sum else (lambda nums: sum(1 for x in nums if x < 0)))
    if is_sum and re.fullmatch(r"(?:总和|元素总和|数组总和|所有元素之和|元素之和|之和|和)", clean):
        return ("sum_all", sum)
    return None


def _list_filter_agg_cases(test, anchor):
    """通用整数序列条件计数/求和/最值核算器（输入 n + n 个整数，每行输出 <标签>:<整数>）。"""
    rule = str(anchor.get("计算与统计口径", "")) + "\n" + str(anchor.get("异常与边界规则", ""))
    inputs = str(anchor.get("输入来源与字段", "")) + "\n" + str(anchor.get("输入样例结构", ""))
    for threshold in re.findall(r"严格(?:大于|小于)(-?\d+)","".join(rule.split())):
        rule = re.sub(r"(?<![\d.-])" + re.escape(threshold) + r"本身不计入(?=[，,。；\n]|$)", "", rule)
    # Explicit exclusions at a strict boundary do not filter the input sequence.
    rule = re.sub(r"等于(-?\d+)不计入(大于|小于)\1的个数(?=[；。，\n]|$)", "", rule)
    if all(re.fullmatch(r"(?:正数|负数)(?:个数|之和)\s*[：:]\s*-?\d+", line.strip())
           for case in test.cases for line in (case.expected or "").splitlines()):
        rule = re.sub(r"(?<!\d)0\s*不计入正数或负数(?:，也不计入正数之和)?", "", rule)
        rule = re.sub(r"等于0忽略(?=[。；\n]|$)", "", rule)
    if re.search(r"排序|去重|连续|子串|下标|平均|均值|矩阵|二维|多组|字符串|单词|词频|字典", rule + inputs):
        return None
    if not re.search(r"整数|数组|列表|nums", inputs + rule, re.I):
        return None
    cases = []
    for case in test.cases:
        fields = case.stdin.split()
        if len(fields) < 2 or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not (1 <= n <= 200 and len(values) == n):
            return None
        raw_exp = case.expected or ""
        lines = raw_exp.splitlines(keepends=True)
        if not (1 <= len(lines) <= 4):
            return None
        rebuilt = []
        tags = []
        for line in lines:
            text = line.rstrip("\r\n")
            eol = line[len(text):]
            m = re.fullmatch(r"([^\r\n:：]+?[：:]\s*)(-?\d+)\s*", text)
            if not m:
                return None
            metric = _parse_list_metric(m[1].rstrip(":： \t"), rule)
            if metric is None:
                return None
            name, fn = metric
            tags.append(name)
            rebuilt.append(f"{m[1]}{fn(values)}{eol}")
        computed = "".join(rebuilt)
        cases.append(_apply_verified_case(case, computed, f"本地序列统计核算：{'+'.join(tags)}"))
    return cases or None


def _char_category_cases(test, anchor):
    """通用单行字符串字符分类计数核算器（英文字母/大小写/数字/元音/其他字符）。"""
    rule = str(anchor.get("计算与统计口径", "")) + "\n" + str(anchor.get("异常与边界规则", ""))
    inputs = str(anchor.get("输入来源与字段", "")) + "\n" + str(anchor.get("输入样例结构", ""))
    if not re.search(r"字符|字符串", rule + inputs):
        return None
    if re.search(r"转大写|转小写|大小写转换|去重|逆序|回文|子串|单词|词频|出现次数|多行", rule + inputs):
        return None
    if "字母" in rule and "数字" in rule and "其他" not in str(anchor.get("输出格式要求", "")):
        rule = re.sub(r"[，；]其余忽略(?=[。；\n]|$)", "", rule)
    if re.search(r"忽略|排除|跳过|不计|不统计|(?:只|仅)统计(?:部分|前|后|符合|满足|连续|指定|奇数|偶数)|不包括|不包含", rule):
        return None
    ci_vowel = "不区分大小写" in rule or ("aeiou" in rule and "AEIOU" in rule)
    cases = []
    for case in test.cases:
        raw_in = case.stdin
        s = raw_in[:-2] if raw_in.endswith("\r\n") else raw_in[:-1] if raw_in.endswith(("\n", "\r")) else raw_in
        if "\n" in s or "\r" in s or not s.isascii():
            return None
        if not s and not re.search(r"空行|空串|空字符串", rule + inputs):
            return None
        if re.search(r"不含空格", rule + inputs) and any(ch.isspace() for ch in s):
            return None
        lines = (case.expected or "").splitlines(keepends=True)
        if not (2 <= len(lines) <= 5):
            return None
        specs = []
        for line in lines:
            text = line.rstrip("\r\n")
            eol = line[len(text):]
            m = re.fullmatch(r"([^\r\n:：]+?[：:]\s*)(\d+)\s*", text)
            if not m:
                return None
            label = re.sub(r"\s+", "", m[1].rstrip(":： \t"))
            kind = None
            if re.fullmatch(r"(?:英文)?字母(?:个数|数量|数)?", label):
                kind = "alpha"
            elif re.fullmatch(r"大写(?:英文字母|字母)?(?:个数|数量|数)?", label):
                kind = "upper"
            elif re.fullmatch(r"小写(?:英文字母|字母)?(?:个数|数量|数)?", label):
                kind = "lower"
            elif re.fullmatch(r"数字(?:字符)?(?:个数|数量|数)?", label):
                kind = "digit"
            elif re.fullmatch(r"元音(?:字母|字符)?(?:个数|数量|数)?", label) and ci_vowel:
                kind = "vowel"
            elif re.fullmatch(r"其他(?:字符)?(?:个数|数量|数)?", label):
                kind = "other"
            if kind is None:
                return None
            specs.append((m[1], kind, eol))
        kinds = [k for _, k, _ in specs]
        if len(set(kinds)) != len(kinds):
            return None
        if "other" in kinds and (
            ("alpha" in kinds and any(k in kinds for k in ("upper", "lower", "vowel")))
            or ("vowel" in kinds and any(k in kinds for k in ("upper", "lower")))
        ):
            return None
        counts = {
            "alpha": sum(("a" <= ch <= "z") or ("A" <= ch <= "Z") for ch in s),
            "upper": sum("A" <= ch <= "Z" for ch in s),
            "lower": sum("a" <= ch <= "z" for ch in s),
            "digit": sum("0" <= ch <= "9" for ch in s),
            "vowel": sum(ch.lower() in "aeiou" for ch in s),
        }
        named_total = sum(counts[k] for k in kinds if k != "other")
        counts["other"] = len(s) - named_total
        if counts["other"] < 0:
            return None
        computed = "".join(f"{prefix}{counts[kind]}{eol}" for prefix, kind, eol in specs)
        cases.append(_apply_verified_case(case, computed, f"本地字符分类核算：{'+'.join(kinds)}"))
    return cases or None


def _sort_summary_cases(test, anchor):
    """通用数组升序/降序排序输出核算器（最小值+最大值+排序序列），独立校验预期不掩盖修正版错误。"""
    rule = str(anchor.get("计算与统计口径", "")) + "\n" + str(anchor.get("输出格式要求", ""))
    # The requested output order can differ from the internal storage order.
    output = str(anchor.get("输出格式要求", ""))
    if ("排序" in rule and "倒序输出" in rule and "最小值" in output and "最大值" in output
            and not re.search(r"部分|去重|绝对值|下标|仅对|只对|忽略|排除", rule)
            and re.search(r"(升序|降序)输出n个数", output)):
        rule = "排序" + output
    if not re.search(r"排序|冒泡|选择排序|插入排序", rule):
        return None
    if re.search(r"部分|仅对|只对|绝对值|排除|忽略|前几个|偶数下标|去重|逆序|倒序|下标|平均|中位数|查找", rule):
        return None
    asc = "升序" in rule or "从小到大" in rule
    desc = "降序" in rule or "从大到小" in rule
    if asc == desc:
        return None
    pattern = re.compile(
        r"([^\n]*最小值[：:] *)-?\d+(\n[^\n]*最大值[：:] *)-?\d+(\n)(-?\d+(?: +-?\d+)*)(\n?)"
    )
    cases = []
    for case in test.cases:
        match = pattern.fullmatch(case.expected or "")
        fields = case.stdin.split()
        if not match or len(fields) < 2 or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not (1 <= n <= 200 and len(values) == n):
            return None
        ordered = sorted(values, reverse=desc)
        seq = " ".join(str(x) for x in ordered)
        computed = f"{match[1]}{min(ordered)}{match[2]}{max(ordered)}{match[3]}{seq}{match[5]}"
        cases.append(_apply_verified_case(case, computed, "本地排序核算：最值+升序序列" if asc else "本地排序核算：最值+降序序列"))
    return cases or None


def _text_metrics(test, anchor):
    """Select a supported operation from the task, then verify its input and output contract."""
    rule = re.sub(r"\s+", "", anchor.get("计算与统计口径", "")).lower()
    if re.search(r"去重|不重复|长度|仅统计|排除|并且|同时|不以|不是|不属于|非元音", rule):
        return None
    if ("单词" in rule and re.search(r"不区分大小写|忽略大小写", rule) and "首字母" in rule
            and re.search(r"元音|(?<![a-z])a[,、]?e[,、]?i[,、]?o[,、]?u(?![a-z])", rule)
            and "尾" not in rule):
        return _initial_counts(test)
    upper = re.search(r"小写.{0,8}(?:转.{0,3}大写|减32|-32)", rule)
    lower = re.search(r"大写.{0,8}(?:转.{0,3}小写|加32|\+32)", rule)
    if bool(upper) == bool(lower) or not re.search(r"转换(?:的)?(?:次数|个数|数量)|统计转换", rule):
        return None
    cases = []
    for case in test.cases:
        text = case.stdin.rstrip("\r\n")
        fmt = re.fullmatch(r"(\S+)([ \t]+)\d+(\n?)", case.expected or "")
        if not fmt or not re.fullmatch(r"[!-~]+", text):
            return None
        converted = text.upper() if upper else text.lower()
        if fmt[1] != converted:
            return None
        changes = sum(a != b for a, b in zip(text, converted))
        cases.append(_apply_verified_case(case, f"{converted}{fmt[2]}{changes}{fmt[3]}", "逐字符比较转换前后的差异数"))
    return cases


def _initial_counts(test):
    cases = []
    distinguishes = False
    probe = None
    for case in test.cases:
        fmt = re.fullmatch(r"(元音开头[:：] *)\d+(\n?)", case.expected or "")
        words = case.stdin.split()
        if not fmt or not words or not all(w.isascii() and w.isalpha() for w in words):
            return None
        first = sum(w[0].lower() in "aeiou" for w in words)
        last = sum(w[-1].lower() in "aeiou" for w in words)
        distinguishes |= first != last
        cases.append(_apply_verified_case(case, f"{fmt[1]}{first}{fmt[2]}", "按英文单词首字母计数"))
        if not probe:
            word = next((w for w in words if w[0].lower() in "aeiou" and w[-1].lower() not in "aeiou"), "ant")
            probe = CaseSpec(name="本机核算·首尾区分", stdin=word,
                             expected=f"{fmt[1]}1{fmt[2]}", expected_source="local_verified",
                             verify_basis="首字母为元音、末字母为辅音")
    if (probe and not distinguishes and len(cases) < MAX_CASES
            and all(c.expected_source == "model" for c in test.cases)):
        cases.append(probe)
    return cases


def _grouped_totals(test, anchor):
    """Count-prefixed key/integer records, summed by key, with a unique extremum."""
    rule = anchor.get("计算与统计口径", "")
    if (not re.search(r"类别|分类|分组", rule) or not re.search(r"累加|求和|合计|汇总", rule)
            or re.search(r"折扣|平均|税|去重|权重|仅|忽略|筛选|超过|前\s*\d", rule)):
        return None
    extrema = set(re.findall(r"最([大小高低])", rule))
    if len(extrema) != 1 or not re.search(r"总额|总和|总金额|总销售额|合计", rule):
        return None
    select = max if extrema.pop() in "大高" else min
    cases = []
    for case in test.cases:
        rows = case.stdin.strip().splitlines()
        fmt = re.fullmatch(r"(\S+)([ \t]+)-?\d+(\n?)", case.expected or "")
        if not fmt or not rows or not re.fullmatch(r"\d{1,4}", rows[0]) or int(rows[0]) != len(rows)-1:
            return None
        totals = {}
        for row in rows[1:]:
            fields = row.split()
            if len(fields) != 2 or not re.fullmatch(r"-?\d{1,8}", fields[1]):
                return None
            key, value = fields
            totals[key] = totals.get(key, 0) + int(value)
        if fmt[1] not in totals or any(abs(t) >= 2**31 for t in totals.values()):
            return None
        best = select(totals.values())
        winners = [key for key, value in totals.items() if value == best]
        if len(winners) != 1:
            return None
        cases.append(_apply_verified_case(case, f"{winners[0]}{fmt[2]}{best}{fmt[3]}", "分组求和后选唯一极值"))
    return cases


def _closed_range_counts(test, anchor):
    """Compose a bounded integer interval with a single explicit counting predicate."""
    rule = str(anchor.get("计算与统计口径", ""))
    bounds = str(anchor.get("异常与边界规则", ""))
    inputs = str(anchor.get("输入来源与字段", ""))
    if "闭区间" not in rule + bounds + inputs or re.search(r"不含|排除|不计端点|左开|右开|半开", rule + bounds + inputs):
        return None
    normalized = re.sub(r"\s+", "", rule).replace("≤", "<=")
    normalized = re.sub(r"^(?:先)?(?:通过指针)?交换使a<=b[，,；;]?(?:再|然后)?", "", normalized)
    parity = re.fullmatch(r"(?:统计|计算|求)?闭区间(?:\[a[,，]b\])?(?:内|中)(奇数|偶数)(?:的)?(?:个数|数量)"
                          r"(?:[，,；;](?:包含|含)(?:两|左右)?端点)?[。]?", normalized)
    cubes = (re.search(r"水仙花数|各位(?:数字)?立方和(?:是否)?等于(?:本身|自身)", rule)
             and re.search(r"计数|统计|个数", rule)
             and not re.search(r"同时|且|不等于|奇数|偶数|倍数|质数|整除|不超过|不小于", rule))
    if parity:
        label = parity[1]
        modulus = int(label == "奇数")

        def count(lo, hi):
            return (hi - modulus) // 2 - (lo - 1 - modulus) // 2
    elif cubes and "三位" in rule + bounds:
        label = "水仙花数"

        def count(lo, hi):
            return sum(sum(int(d)**3 for d in str(n)) == n
                       for n in range(max(100, lo), min(999, hi)+1))
    else:
        return None
    # When the checklist also quotes an exclusive loop bound, only correct
    # counts that are invariant to whether the right endpoint is included.
    ambiguous_end = bool(re.search(r"b\s*[-−]\s*1|range\(a,\s*b\)", rule + bounds))
    results = []
    endpoint = None
    for case in test.cases:
        fields = case.stdin.split()
        fmt = re.fullmatch(rf"((?:{label})?个数[：:] *)\d+(\n?)", case.expected or "")
        if not fmt or len(fields) != 2 or not all(re.fullmatch(r"[+-]?[0-9]{1,9}", v) for v in fields):
            return None
        lo, hi = map(int, fields)
        if lo > hi:
            if "交换" not in rule + bounds:
                return None
            lo, hi = hi, lo
        if ambiguous_end and count(hi, hi):
            results.append(case)
            continue
        computed = f"{fmt[1]}{count(lo, hi)}{fmt[2]}"
        checked = _apply_verified_case(case, computed, f"闭区间独立核算：{label}个数")
        if checked.expected != case.expected:
            checked = checked.model_copy(update={"name": f"本机核算·{label}计数{len(results)+1}"})
        results.append(checked)
        if parity and lo < hi and (hi-lo)%2 and len(test.cases) >= 2:
            endpoint = CaseSpec(name="本机核算·奇偶数量不同", stdin=f"{lo} {hi-1}\n",
                                expected=f"{fmt[1]}{count(lo, hi-1)}{fmt[2]}", expected_source="local_verified",
                                verify_basis="闭区间缩短一项，使奇偶数量不同")
        if (not parity and case.expected_source == "model" and 100 <= lo < hi <= 999
                and count(lo, hi) and not count(hi, hi)):
            # Reuse a valid subinterval ending at a hit, so '<' and '<=' diverge.
            last = next((x for x in range(hi-1, lo, -1) if count(x, x)), None)
            if last is not None:
                endpoint = CaseSpec(name="本机核算·右端点命中", stdin=f"{lo} {last}\n",
                                    expected=computed, expected_source="local_verified",
                                    verify_basis="截去末尾不满足条件的整数，闭区间计数不变")
    if parity and any((int(c.stdin.split()[1])-int(c.stdin.split()[0]))%2 == 0 for c in results):
        endpoint = None
    if (endpoint and not ambiguous_end and len(results) < MAX_CASES and all(c.expected_source == "model" for c in test.cases)
            and not any(c.stdin.split() == endpoint.stdin.split() for c in results)):
        results.append(endpoint)
    return results


def _diagonal_and_rows(test, rule, reply):
    """Compute both diagonals independently. Never resolve a conflicting task from stdout."""
    if not re.search(r"最大行和|行和.{0,5}最大", rule):
        return None
    directions = set(re.findall(r"([主副])对角线", rule))
    if len(directions) != 1 or re.search(r"绝对值|去重|负数除外|仅正|取模", rule):
        return None
    direction = directions.pop()
    code = next((b["code"] for b in FENCE_BLOCK.finditer(reply)
                 if b["language"] in {"c", "python", "py"}), "")
    probe = None
    discriminates = False
    opposite = "主" if direction == "副" else "副"
    conflict = opposite + "对角线" in code
    results = []
    for case in test.cases:
        fmt = re.fullmatch(r"([主副]?对角线(?:和)?[：:] *)-?\d+(\s+最大行和[：:] *)-?\d+(\n?)",
                           case.expected or "")
        fields = case.stdin.split()
        if not fmt or not fields or not all(re.fullmatch(r"-?\d{1,6}", x) for x in fields):
            return None
        n, *values = map(int, fields)
        if not 1 <= n <= 50 or len(values) != n*n:
            return None
        rows = [values[i:i+n] for i in range(0, len(values), n)]
        main = sum(row[i] for i, row in enumerate(rows))
        secondary = sum(row[-1-i] for i, row in enumerate(rows))
        maximum = max(map(sum, rows))
        discriminates |= main != secondary
        if n >= 2 and main == secondary and not conflict and len(test.cases) >= 2:
            # Swap two entries in a row, preserving its sum and the value domain.
            for i, row in enumerate(rows):
                if row[i] == row[-1-i]:
                    continue
                delta = row[-1-i] - row[i]
                row[i], row[-1-i] = row[-1-i], row[i]
                data = "\n".join(" ".join(map(str, r)) for r in rows)
                value = main + delta if direction == "主" else secondary - delta
                probe = CaseSpec(name="本机核算·非对称方阵", stdin=f"{n}\n{data}\n",
                                 expected=f"{fmt[1]}{value}{fmt[2]}{maximum}{fmt[3]}",
                                 expected_source="local_verified", verify_basis="行内交换，区分主副对角线")
                break
        if conflict or fmt[1].startswith(opposite):
            note = f"主副对角线要求冲突，待核对。主对角线和 {main}，副对角线和 {secondary}，最大行和 {maximum}。"
            results.append(case.model_copy(update={"verify_basis": note}))
            continue
        diagonal = main if direction == "主" else secondary
        expected = f"{fmt[1]}{diagonal}{fmt[2]}{maximum}{fmt[3]}"
        results.append(_apply_verified_case(case, expected, f"方阵独立核算：{direction}对角线和、最大行和"))
    if (probe and not discriminates and len(results) < MAX_CASES
            and not re.search("对称|有序|升序|降序|递增|递减", rule)
            and all(c.expected_source == "model" and opposite not in (c.expected or "") for c in test.cases)):
        results.append(probe)
    return results


def _max_row_cases(test, anchor):
    """Only accept explicit first-on-tie row sums and a rectangular input."""
    rule = re.sub(r"\s+", "", anchor.get("计算与统计口径", ""))
    if (not re.fullmatch(r"逐行求和[，,]取(?:元素之和|行和)最大的行[，,]并列时保留(?:首次达到最大值|最先出现)的行", rule)
            or not re.search("行.*列", anchor.get("输入来源与字段", "") + anchor.get("输入样例结构", ""))
            or re.search("从0开始|零开始|下标从0", anchor.get("输出格式要求", ""))):
        return None
    checked = []
    for case in test.cases:
        fields = case.stdin.split()
        fmt = re.fullmatch(r"第\d+行( +和[:：] *)-?\d+(\n?)", case.expected or "")
        if not fmt or len(fields)<3 or not all(re.fullmatch(r"-?\d{1,7}", x) for x in fields):
            return None
        rows, cols, *data = map(int, fields)
        if not (1 <= rows <= 100 and 1 <= cols <= 100 and rows*cols == len(data)):
            return None
        sums = [sum(data[i:i+cols]) for i in range(0,len(data),cols)]
        best = max(sums)
        expected = f"第{sums.index(best)+1}行{fmt[1]}{best}{fmt[2]}"
        checked.append(_apply_verified_case(case, expected, "按行独立求和，取首次最大值及从1开始的行号"))
    return checked


def _filtered_average(test, anchor):
    """Verify a single parity filter and add a fractional probe from observed values."""
    rule = re.sub(r"\s+", "", anchor.get("计算与统计口径", ""))
    match = re.fullmatch(r"(?:筛选|筛出|统计|求)(?:所有)?(奇数|偶数)(?:的|，统计)?个数(?:[与和及]|并求)平均值[，,]保留([1-6])位小数", rule)
    if not match or not re.search("一行(?:空格分隔的)?整数", anchor.get("输入来源与字段", "")):
        return None
    label, digits = match[1], int(match[2])
    results, values = [], []
    fractional = False
    for case in test.cases:
        fmt = re.fullmatch(rf"({label}个数[:：] *)\d+(\n平均值[:：] *)-?\d+\.\d{{{digits}}}(\n?)", case.expected or "")
        fields = case.stdin.split()
        if not fmt or not fields or not all(re.fullmatch(r"-?\d{1,7}", x) for x in fields):
            return None
        selected = [x for x in map(int, fields) if x % 2 == int(label == "奇数")]
        if not selected:
            return None
        def render(nums):
            return f"{fmt[1]}{len(nums)}{fmt[2]}{sum(nums)/len(nums):.{digits}f}{fmt[3]}"
        fractional |= bool(sum(selected) % len(selected))
        values.extend(selected)
        results.append(_apply_verified_case(case, render(selected), "按奇偶筛选后核算个数与平均值"))
    if (not fractional and len(results) < MAX_CASES and all(c.expected_source == "model" for c in test.cases)
            and not re.search("去重|互异|不重复|有序|至少.{1,3}个数", str(anchor))):
        a = values[0]
        b = next((x for x in values if (x-a) % 3), None)
        if b is not None:
            probe = [a, a, b]
            results.append(CaseSpec(name="本机核算·区分整除与除法", stdin=" ".join(map(str, probe)),
                                    expected=render(probe), expected_source="local_verified",
                                    verify_basis="筛选后总和不能整除元素数"))
    return results


def _intersection_cases(test, anchor):
    rule = re.sub(r"\s+", "", str(anchor.get("计算与统计口径", "")))
    if not re.fullmatch(r"(?:取|求)?两个列表(?:的)?交集(?:并|，)?去重(?:，|并)?按数值升序", rule):
        return None
    results = []
    for case in test.cases:
        lines = case.stdin.splitlines()
        if len(lines) != 2 or not all(re.fullmatch(r" *-?\d{1,9}(?: +-?\d{1,9})* *", line) for line in lines):
            return None
        a, b = (set(map(int, line.split())) for line in lines)
        expected = " ".join(map(str, sorted(a & b)))
        results.append(_apply_verified_case(case, expected, "整数集合独立核算：交集去重升序"))
    return results


def video_divisor(anchor):
    rule = str((anchor or {}).get("计算与统计口径", ""))
    hits = re.findall(r"被\s*([1-9]\d{0,3})\s*整除", rule)
    if len(hits) != 1 or re.search(r"不能|不被|非零|正数|负数|排除|去重|不含|只统计|且|范围|区间|下标|加权|余数|正整数|大于|小于|偶数中|奇数中|或者|除外", rule):
        return None
    return int(hits[0])


def _video_divisible_count(test, anchor):
    """Recalculate only a uniquely labeled count, never certify unrelated fields."""
    k = video_divisor(anchor)
    if not k:
        return None
    label = re.compile(rf"(?m)^能?被\s*{k}\s*整除的个数(?:为)?[：:] *(\d+)[ \t]*$")
    cases = []
    changed = False
    for case in test.cases:
        fields = case.stdin.split()
        text = case.expected or ""
        hits = list(label.finditer(text))
        if (len(hits) == 1 and 2 <= len(fields) <= 51 and all(re.fullmatch(r"-?\d{1,9}", x) for x in fields)
                and int(fields[0]) == len(fields)-1):
            n = sum(int(x) % k == 0 for x in fields[1:])
            a, b = hits[0].span(1)
            if int(text[a:b]) != n:
                case = _apply_verified_case(case, text[:a]+str(n)+text[b:], f"仅核算被{k}整除的元素个数，包含零和负倍数")
                changed = True
        cases.append(case)
    return cases if changed else None


def review_integer_cases(reply, test, anchor, *, video=False):
    """Recompute only model-generated cases before running either program; never overwrite trusted samples."""
    if not test.cases or test.approved_file:
        return reply, test
    block = next((b for b in FENCE_BLOCK.finditer(reply) if b["language"] == "visionsoul-cases"), None)
    if not block:
        return reply, test
    tagged = tag_case_sources(test, anchor)
    builders = (
        lambda t, a: _diagonal_and_rows(t, str(a.get("计算与统计口径", "")), reply),
        _closed_range_counts,
        _intersection_cases,
        _filtered_average,
        _text_metrics,
        _grouped_totals,
        _array_statistics_cases,
        _string_transform_cases,
        _sorted_even_idx_cases,
        _leap_year_range_cases,
        _score_stats_cases,
        _max_row_cases,
        _matrix_row_stat_cases,
        _matrix_diag_cases,
        _array_search_cases,
    )
    if video:
        builders += (_video_divisible_count, _list_filter_agg_cases, _char_category_cases, _sort_summary_cases)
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
