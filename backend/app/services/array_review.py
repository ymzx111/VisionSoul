"""Independent stdin oracles for supported C array exercises."""
import json
import re

from app.services.source_files import FENCE_BLOCK, parse_task_checklist
from app.services.python_sandbox import CaseSpec
from app.services.fill_analysis import TEMPLATE_TOKEN


def _fix_swap(code):
    # Match the complete symmetric swap, never a read, count or output loop.
    masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), code)
    pattern = (r"\bfor\s*\(\s*(?:int\s+)?(\w+)\s*=\s*0\s*;\s*\1\s*<\s*(\w+)"
               r"\s*;\s*(?:\1\s*\+\+|\+\+\s*\1)\s*\)\s*\{\s*(?:int\s+)?(\w+)\s*=\s*"
               r"(\w+)\s*\[\s*\1\s*\]\s*;\s*\4\s*\[\s*\1\s*\]\s*=\s*"
               r"\4\s*\[\s*\2\s*-\s*1\s*-\s*\1\s*\]\s*;\s*"
               r"\4\s*\[\s*\2\s*-\s*1\s*-\s*\1\s*\]\s*=\s*\3\s*;\s*\}")
    swap = re.search(pattern, masked)
    if not swap:
        return code
    end = swap.end(2)
    return code[:end] + " / 2 /* 每对元素只交换一次 */" + code[end:]


def _formats(code):
    clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], code)
    literals = re.findall(r'\bprintf\s*\(\s*("(?:\\.|[^"\\])*")\s*[,)]', clean)
    try:
        formats = [json.loads(s) for s in literals]
    except ValueError:
        return
    if len(formats) != 9 or len(re.findall(r"\bprintf\s*\(", clean)) != 9:
        return
    for fmt, count in zip(formats, (0, 1, 0, 1, 0, 1, 1, 1, 1)):
        if fmt.count("%") != count or fmt.count("%d") != count:
            return
    if ("逆序" in formats[2] and "3整除" in formats[5] and "最小" in formats[6]
            and any(f"是{word}" in formats[7] and "不是" not in formats[7]
                    and f"不是{word}" in formats[8] for word in ("质数", "素数"))):
        return formats
    if ("逆序" in formats[2] and "偶数" in formats[5] and "最大" in formats[6]
            and "偶数" in formats[7] and "奇数" in formats[8]):
        return formats


def _expected(fmt, values):
    n = len(values)
    if "3整除" in fmt[5]:
        prime = n > 1 and all(n % i for i in range(2, n))
        return (fmt[0] + fmt[1] % n + fmt[2] + "".join(fmt[3] % x for x in reversed(values))
                + fmt[4] + fmt[5] % sum(x % 3 == 0 for x in values) + fmt[6] % min(values)
                + fmt[7 if prime else 8] % n)
    return (fmt[0] + fmt[1] % n + fmt[2] + "".join(fmt[3] % x for x in reversed(values))
            + fmt[4] + fmt[5] % sum(x % 2 == 0 for x in values) + fmt[6] % max(values)
            + fmt[7 + n % 2] % n)


def recover_reverse_delivery(reply):
    """Check the known reverse/even/max contract even when slot metadata is unusable.

    Only the delivered solution is changed. Never infer a student answer from it.
    """
    task = parse_task_checklist(reply)
    if not task or not all(word in task["计算与统计口径"] for word in ("逆序", "偶数", "最大")):
        return reply
    if "奇偶" not in task["计算与统计口径"] and "奇偶" not in task["输出格式要求"]:
        return reply
    blocks = list(FENCE_BLOCK.finditer(reply))
    if (len(blocks) not in (1, 2) or blocks[0]["language"] != "c"
            or len(blocks) == 2 and blocks[1]["language"] != "visionsoul-cases"):
        return reply
    source = blocks[0]
    code = source["code"]
    fmt = _formats(code)
    if not fmt or "偶数" not in fmt[5]:
        return reply
    masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), code)
    if not re.search(r"\bint\s+(?:\w+\s*,\s*)*a\s*\[\s*100\s*\]", masked):
        return reply
    # Require the complete linked statements. Do not patch isolated comparisons.
    patterns = [
        (r"if\s*\(\s*a\s*\[\s*i\s*\]\s*%\s*2\s*==\s*([01])\s*\)\s*\{?\s*evenCount\s*\+\+\s*;", "0"),
        (r"temp\s*=\s*a\s*\[\s*i\s*\]\s*;\s*a\s*\[\s*i\s*\]\s*=\s*a\s*\[\s*n\s*-\s*1\s*-\s*i\s*\]\s*;\s*"
         r"a\s*\[\s*n\s*-\s*1\s*-\s*i\s*\]\s*=\s*(temp|a\s*\[\s*i\s*\])\s*;", "temp"),
        (r"if\s*\(\s*a\s*\[\s*i\s*\]\s*([<>])\s*max\s*\)\s*\{?\s*max\s*=\s*a\s*\[\s*i\s*\]\s*;", ">"),
        (r"if\s*\(\s*n\s*%\s*2\s*==\s*([01])\s*\)\s*\{?\s*printf\s*\(", "0"),
    ]
    edits = []
    for pattern, replacement in patterns:
        matches = list(re.finditer(pattern, masked))
        if len(matches) != 1:
            return reply
        start, end = matches[0].span(1)
        edits.append((start, end, replacement))
    for start, end, replacement in sorted(edits, reverse=True):
        code = code[:start] + replacement + code[end:]
    code = _fix_swap(code)
    if len(blocks) == 2:
        # Preserve the original inputs. Recompute only the known output contract.
        from app.services.local_ide import split_model_cases
        test = split_model_cases(reply)[1]
        if test.cases:
            adjusted = reply[:source.start("code")] + code + reply[source.end("code"):]
            reviewed, checked = review_array_reply(adjusted, test, None)
            return reviewed if checked is not test else reply
        if test.approved_file:
            return reply
    cases = []
    for values in ([5, 3, 9, 4, 2], [0, -3, 6, 8]):
        cases.append(dict(name="本机核算·长度" + str(len(values)),
                          stdin=f"{len(values)}\n" + " ".join(map(str, values)) + "\n",
                          expected=_expected(fmt, values)))
    payload = json.dumps(cases, ensure_ascii=False) + "\n"
    if len(blocks) == 2:
        reply = reply[:blocks[1].start("code")] + payload + reply[blocks[1].end("code"):]
    else:
        reply = reply[:source.end()] + "\n" + "```visionsoul-cases\n" + payload + "```\n" + reply[source.end():]
    return reply[:source.start("code")] + code + reply[source.end("code"):]


def _review_array_statistics(reply, test, code, block):
    """Independently check the three-line sum / maximum / even count contract."""
    task = parse_task_checklist(reply)
    if not task:
        return reply, test
    inputs = re.sub(r"\s+", "", task["输入来源与字段"])
    rule = re.sub(r"\s+", "", task["计算与统计口径"])
    output = re.sub(r"\s+", "", task["输出格式要求"])
    # Match the three operations in order; qualifiers such as "positive only"
    # or "distinct" must not be silently treated as whole-array statistics.
    operations = (r"(?:计算|统计)?(?:数组|全部|所有)?(?:元素)?(?:总和|之和|求和)(?:累加(?:全部元素)?)?"
                  r"[、,，;；](?:取|求)?最大值(?:为(?:全部元素中)?最大值)?"
                  r"[、,，;；和及](?:统计)?偶数(?:个数|数量)?(?:[为按]余数?0(?:的个数|计数))?[。.]?")
    if ("n个整数" not in inputs or task["字段分隔符"] not in {"空白", "换行"}
            or not re.fullmatch(operations, rule)
            or not re.search(r"(?:总和|元素之和|sum|total)[、,，](?:最大值|max)[、,，和及](?:偶数个数|偶数数量|even)", output)
            or not re.search(r"逐行|三行|3行|换行|各占一行", output)
            or re.search(r"去重|不重复|不同的|非零|正偶数|下标|位置|不含|排除|忽略|绝对值|多组|取模|分组|过滤|奇数|倒序|逆序",
                         str(task))):
        return reply, test
    clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], code)
    arrays = re.findall(r"\bint\s+\w+\s*\[\s*([1-9]\d{0,5})\s*\]", clean)
    formats = re.findall(r'\bprintf\s*\(\s*"([^"]*)"', clean)
    if (len(arrays) != 1 or formats != [r"%d\n"] * 3
            or len(re.findall(r"\b(?:printf|putchar|puts|fprintf)\s*\(", clean)) != 3):
        return reply, test

    updated = []
    for case in test.cases:
        parts = case.stdin.split()
        if (not parts or not all(re.fullmatch(r"[+-]?[0-9]{1,9}", p) for p in parts)
                or not re.fullmatch(r"-?\d+\r?\n-?\d+\r?\n-?\d+(?:\r?\n)?", case.expected or "")):
            return reply, test
        n, *values = map(int, parts)
        if n != len(values) or not 1 <= n <= int(arrays[0]):
            return reply, test
        total = 0
        for value in values:
            total += value
            if not -(2**31) <= total < 2**31:
                return reply, test
        # Count each element, including repeated values, negatives and zero.
        expected = [total, max(values), sum(x % 2 == 0 for x in values)]
        if list(map(int, case.expected.splitlines())) != expected:
            case = case.model_copy(update={"expected": "".join(f"{v}\n" for v in expected),
                                           "name": ("本机核算·" + (case.name or "数组统计"))[:40]})
        updated.append(case)
    if updated == test.cases:
        return reply, test
    payload = json.dumps([c.model_dump() for c in updated], ensure_ascii=False)
    return (reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):],
            test.model_copy(update={"cases": updated}))


def review_count_max(reply, fill):
    """Check a threshold count, sum, maximum and parity from the stated output labels."""
    if not fill or fill.language != "c" or fill.missing or fill.uncertain:
        return reply
    from app.services.fill_analysis import filled_source, template_blanks
    from app.services.local_ide import split_model_cases
    original, _ = filled_source(fill.template, template_blanks(fill.template, "c"), fill.answers)
    blocks = list(FENCE_BLOCK.finditer(reply))
    if not blocks or blocks[0]["language"] != "c" or len(blocks) > 2:
        return reply
    if len(blocks) == 2 and blocks[1]["language"] != "visionsoul-cases":
        return reply
    source = blocks[0]
    code = source["code"]
    pattern = r'\bprintf\s*\(\s*("(?:\\.|[^"\\])*")\s*[,)]'
    raw = list(re.finditer(pattern, original))
    out = list(re.finditer(pattern, code))
    if len(raw) != 7 or len(out) != 7:
        return reply
    try:
        fmt = [json.loads(m[1]) for m in raw]
    except ValueError:
        return reply
    threshold = re.search(r"大于\s*(-?\d{1,8})\s*的个数", fmt[2])
    if not threshold or not all(label in s for label, s in zip(
            ("输入", "输入", "大于", "总和", "最大值", "是偶数", "是奇数"), fmt)):
        return reply
    if any(s.count("%") != n or s.count("%d") != n for s,n in zip(fmt, (0,1,1,1,1,1,1))):
        return reply
    def normalize(text):
        return re.sub(r"\s+", "", text.replace("：", ":"))
    # The original output label is part of the question, not an editable
    # answer. A generated minimum label must not reverse the grading target.
    label_drift = ("最小值" in out[4][1] and "最大值" in raw[4][1]
                   and normalize(out[4][1].replace("最小值", "最大值")) == normalize(raw[4][1])
                   and re.match(r"\s*max\s*\)", original[raw[4].end():])
                   and re.match(r"\s*max\s*\)", code[out[4].end():]))
    if any(normalize(a[1]) != normalize(b[1]) and not (i == 4 and label_drift)
           for i, (a, b) in enumerate(zip(raw, out))):
        return reply
    clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], code)
    compact = normalize(clean)
    if not all(s in compact for s in ("a[50]", "max=a[0];", "max=a[i];", "n%2==0",
                                       "a[i]>" + threshold[1] + ")", "count++", "sum=0")):
        return reply
    for a,b in reversed(list(zip(raw, out))):
        code = code[:b.start(1)] + a[1] + code[b.end(1):]
    masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), code)
    comparisons = list(re.finditer(
        r"\bif\s*\(\s*a\s*\[\s*i\s*\]\s*([<>])\s*max\s*\)\s*\{?\s*max\s*=\s*a\s*\[\s*i\s*\]\s*;", masked))
    if len(comparisons) != 1:
        return reply
    pos = comparisons[0].start(1)
    code = code[:pos] + ">" + code[pos+1:]
    if label_drift:
        code = TEMPLATE_TOKEN["c"].sub(
            lambda m: "// 维护当前最大值" if m[0].startswith("//") and "最小值" in m[0] else m[0], code)
    test = split_model_cases(reply)[1]
    if test.approved_file:
        return reply
    cases = []
    inputs = [(c.name, c.stdin) for c in test.cases] or [
        ("正负混合", "4\n-2 0 18 5\n"), ("单个元素", "1\n7\n")]
    for name, stdin in inputs:
        parts = stdin.split()
        if not parts or not all(re.fullmatch(r"-?\d{1,7}", p) for p in parts):
            return reply
        n, *values = map(int, parts)
        if not 1 <= n <= 50 or len(values) != n:
            return reply
        expected = (fmt[0] + fmt[1] % n + fmt[2] % sum(x > int(threshold[1]) for x in values)
                    + fmt[3] % sum(values) + fmt[4] % max(values) + fmt[5 + n%2] % n)
        cases.append(dict(name=name, stdin=stdin, expected=expected))
    payload = json.dumps(cases, ensure_ascii=False) + "\n"
    if len(blocks) == 2:
        reply = reply[:blocks[1].start("code")] + payload + reply[blocks[1].end("code"):]
    else:
        fence = chr(96)*3
        reply = reply[:source.end()] + "\n" + fence + "visionsoul-cases\n" + payload + fence + "\n" + reply[source.end():]
    prefix = reply[:source.start("code")]
    if label_drift:
        prefix = prefix.replace("最小值", "最大值")
    return prefix + code + reply[source.end("code"):]


def _ten_integer_stats(reply, test, source, block):
    """Recompute whole-array extrema and mean only for the fixed ten-input contract."""
    code = source["code"]
    task = parse_task_checklist(reply)
    if not task or not re.search(r"(?:10|十)\s*个整数", task["输入来源与字段"]):
        return reply, test
    clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], code)
    compact = re.sub(r"\s+", "", clean)
    if not all(s in compact for s in ("a[10]", "max=a[0];", "min=a[0];", "sum=0;",
                                      "if(max>min)", 'scanf("%d",&a[i])')):
        return reply, test
    if not any(s in compact for s in ("sum/10.0", "(float)sum/10", "(double)sum/10", "sum*1.0/10",
                                       "(sum+a[0])/10.0")):
        return reply, test
    if not ("sum=sum+a[i];" in compact or "sum+=a[i];" in compact):
        return reply, test
    literals = re.findall(r'\bprintf\s*\(\s*("(?:\\.|[^"\\])*")\s*[,)]', clean)
    if len(literals) != 6:
        return reply, test
    try:
        fmt = [json.loads(s) for s in literals]
    except ValueError:
        return reply, test
    if (not all(label in s for label, s in zip(("输入", "最大", "最小", "平均", "大于", "不大于"), fmt))
            or [re.findall(r"%[^%]*?[df]", s) for s in fmt] != [[], ["%d"], ["%d"], ["%.2f"], [], []]
            or sum(s.count("%") for s in fmt) != 3):
        return reply, test
    # Fix only the delivered program, leaving the original student run intact.
    loop = re.compile(r"\bfor\s*\(\s*i\s*=\s*(1)\s*;\s*i\s*<\s*10\s*;\s*i\+\+\s*\)")
    masked = TEMPLATE_TOKEN["c"].sub(lambda m: " " * len(m[0]), code)
    loops = list(loop.finditer(masked))
    if len(loops) == 1 and "sum=a[0];" not in compact and "sum+=a[0];" not in compact:
        i = loops[0].start(1)
        if not re.search(r"\bsum\s*(?:\+=|=\s*sum\s*\+)\s*a\s*\[\s*i\s*\]", masked[i:].split("}")[0]):
            return reply, test
        code = code[:i] + "0 /* 首项也参与求和 */" + code[i+1:]
    cases = []
    for case in test.cases:
        parts = case.stdin.split()
        if len(parts) != 10 or not all(re.fullmatch(r"[+-]?\d{1,8}", p) for p in parts):
            return reply, test
        values = list(map(int, parts))
        hi, lo = max(values), min(values)
        expected = fmt[0] + fmt[1] % hi + fmt[2] % lo + fmt[3] % (sum(values)/10) + fmt[4 if hi > lo else 5]
        cases.append(case.model_copy(update={"expected": expected}))
    if source.end() > block.start():
        return reply, test
    payload = json.dumps([c.model_dump() for c in cases], ensure_ascii=False)
    reply = reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):]
    return reply[:source.start("code")] + code + reply[source.end("code"):], test.model_copy(update={"cases": cases})


def _negative_mean(reply, test, code, block):
    clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], code)
    compact = re.sub(r"\s+", "", clean)
    if not all(s in compact for s in ("a[50]", "a[i]<0", "negCount++", "sum=0", "floatavg;", "avg=")):
        return reply, test
    if not ("sum=sum+a[i];" in compact or "sum+=a[i];" in compact):
        return reply, test
    try:
        fmt = [json.loads(s) for s in re.findall(r'\bprintf\s*\(\s*("(?:\\.|[^"\\])*")\s*[,)]', clean)]
    except ValueError:
        return reply, test
    if len(fmt) != 5 or not all(label in s for label, s in zip(("输入", "输入", "负数", "总和", "平均"), fmt)):
        return reply, test
    if not all(s.count("%") == int(bool(f)) and f in s for s,f in zip(fmt, ("", "%d", "%d", "%d", "%.2f"))):
        return reply, test
    cases = []
    for case in test.cases:
        parts = case.stdin.split()
        if not parts or not all(re.fullmatch(r"-?\d{1,5}", p) for p in parts):
            return reply, test
        n, *values = map(int, parts)
        if not 1 <= n <= 50 or n != len(values):
            return reply, test
        total = sum(values)
        expected = fmt[0] + fmt[1] % n + fmt[2] % sum(x < 0 for x in values) + fmt[3] % total + fmt[4] % (total/n)
        cases.append(case.model_copy(update={"expected": expected}))
    payload = json.dumps([c.model_dump() for c in cases], ensure_ascii=False)
    return reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):], test.model_copy(update={"cases": cases})


def review_array_reply(reply, test, fill):
    if (fill is not None and fill.language != "c") or not test.cases or test.approved_file:
        return reply, test
    blocks = list(FENCE_BLOCK.finditer(reply))
    source = next((b for b in blocks if b["language"] == "c"), None)
    cases = next((b for b in blocks if b["language"] == "visionsoul-cases"), None)
    if not source or not cases:
        return reply, test
    template = fill.template if fill is not None else source["code"]
    if "逆序" not in template:
        if "平均" in source["code"] and "负数" in source["code"]:
            return _negative_mean(reply, test, source["code"], cases)
        if "平均" in source["code"] and "最大" in source["code"] and "最小" in source["code"]:
            return _ten_integer_stats(reply, test, source, cases)
        return _review_array_statistics(reply, test, source["code"], cases)
    fmt = _formats(source["code"])
    if not fmt:
        return reply, test
    if "3整除" in fmt[5]:
        if not ("3整除" in template and "最小" in template
                and re.search(r"n.{0,8}(质数|素数)", template)
                and re.search(r"\bn\s*%", source["code"])):
            return reply, test
    elif not (all(word in template for word in ("最大", "偶数", "奇数"))
              and re.search(r"\bn\s*%\s*2\b", template + "\n" + source["code"])):
        return reply, test
    code = _fix_swap(source["code"])
    updated = []
    for case in test.cases:
        parts = case.stdin.split()
        if not parts or not all(re.fullmatch(r"-?[0-9]{1,9}", p) for p in parts):
            return reply, test
        n, *values = map(int, parts)
        if n != len(values) or not 1 <= n <= 100:
            return reply, test
        expected = _expected(fmt, values)
        if len(expected) > 4096:
            return reply, test
        updated.append(case.model_copy(update={"expected": expected}))
    # Keep the maximum visible even after a faulty mirror copy, to isolate comparisons.
    if len(updated) < 3 and re.search(r"\bint\s+(?:\w+\s*,\s*)*\w+\s*\[\s*100\s*\]", code):
        values = [0, 3, -6, 2] if "3整除" in fmt[5] else [5, 3, 9, 4, 2]
        stdin = f"{len(values)}\n" + " ".join(map(str, values)) + "\n"
        if not any(c.stdin.split() == stdin.split() for c in updated):
            updated.append(CaseSpec(name="本机核算·非对称数组", stdin=stdin, expected=_expected(fmt, values)))
    test = test.model_copy(update={"cases": updated})
    payload = json.dumps([c.model_dump() for c in updated], ensure_ascii=False)
    reply = reply[:cases.start("code")] + payload + "\n" + reply[cases.end("code"):]
    return reply.replace(source["code"], code, 1), test

def review_boundary_cases(reply, test, fill):
    """Only use model cases with a recognized task and independently calculable output."""
    if not fill or not test.cases or test.approved_file or any(
            c.expected_source not in (None, "model") for c in test.cases):
        return reply, test
    task = (parse_task_checklist(reply) or {}).get("计算与统计口径", "")
    block = next((b for b in FENCE_BLOCK.finditer(reply) if b["language"] == "visionsoul-cases"), None)
    if not block:
        return reply, test
    cases = list(test.cases)
    extra = None
    if fill.language == "c" and ("去重" in task or "二分查找" in task):
        search = "二分查找" in task
        for c in cases:
            parts = c.stdin.split()
            if not parts or not all(re.fullmatch(r"-?[0-9]{1,8}", p) for p in parts):
                return reply, test
            n = int(parts[0])
            values = list(map(int, parts[2 if search else 1:]))
            if n != len(values) or n < 2 or sorted(values) != values:
                return reply, test
            if search:
                target = int(parts[1])
                if len(set(values)) != n:
                    return reply, test
                fmt = re.fullmatch(r"(下标[:：] *)-?\d+(\n?)", c.expected or "")
                if not fmt or int((c.expected or "").removeprefix(fmt[1])) != (
                        values.index(target) if target in values else -1):
                    return reply, test
                if target == values[-1]:
                    return reply, test
                stdin = f"{n} {values[-1]}\n" + " ".join(map(str, values)) + "\n"
                expected = f"{fmt[1]}{n-1}{fmt[2]}"
            else:
                fmt = re.fullmatch(r"(个数[:：] *)\d+( +末位[:：] *)-?\d+(\n?)", c.expected or "")
                if not fmt or c.expected != f"{fmt[1]}{len(set(values))}{fmt[2]}{values[-1]}{fmt[3]}":
                    return reply, test
                if values[-1] != values[-2]:
                    return reply, test
                values[-1] += 1
                stdin = f"{n}\n" + " ".join(map(str, values)) + "\n"
                expected = f"{fmt[1]}{len(set(values))}{fmt[2]}{values[-1]}{fmt[3]}"
            if not extra and len(stdin) <= 4096:
                extra = CaseSpec(name="本机核算·末位边界", stdin=stdin, expected=expected,
                                 expected_source="local_verified")
        if not extra or len(cases) >= 8:
            return reply, test
        cases.append(extra)
    elif (fill.language == "python" and "首字母" in task and "不区分大小写" in task
          and "a,e,i,o,u" in task.lower().replace(" ", "") and "单词" in task):
        for i,c in enumerate(cases):
            fmt = re.fullmatch(r"(元音开头[:：] *)\d+(\n?)", c.expected or "")
            words = c.stdin.split()
            if not fmt or not words or not all(w.isascii() and w.isalpha() for w in words):
                return reply, test
            count = sum(w[0].lower() in "aeiou" for w in words)
            expected = f"{fmt[1]}{count}{fmt[2]}"
            if expected != c.expected:
                cases[i] = c.model_copy(update=dict(expected=expected, raw_expected=c.expected,
                                                    expected_source="local_verified"))
    if cases == test.cases:
        return reply, test
    payload = json.dumps([c.model_dump(include={"name","stdin","expected"}) for c in cases], ensure_ascii=False)
    return reply[:block.start("code")] + payload + "\n" + reply[block.end("code"):], test.model_copy(update={"cases":cases})
