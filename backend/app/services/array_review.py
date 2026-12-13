"""Independent stdin oracles for supported C array reversal exercises."""
import json
import re

from app.services.source_files import FENCE_BLOCK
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


def review_array_reply(reply, test, fill):
    if fill.language != "c" or not test.cases or test.approved_file:
        return reply, test
    blocks = list(FENCE_BLOCK.finditer(reply))
    source = next((b for b in blocks if b["language"] == "c"), None)
    cases = next((b for b in blocks if b["language"] == "visionsoul-cases"), None)
    if not source or not cases or "逆序" not in fill.template:
        return reply, test
    fmt = _formats(source["code"])
    if not fmt:
        return reply, test
    if "3整除" in fmt[5]:
        if not ("3整除" in fill.template and "最小" in fill.template
                and re.search(r"n.{0,8}(质数|素数)", fill.template)
                and re.search(r"\bn\s*%", source["code"])):
            return reply, test
    elif not (all(word in fill.template for word in ("最大", "偶数", "奇数"))
              and re.search(r"\bn\s*%\s*2\b", fill.template + "\n" + source["code"])):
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
    if len(updated) < 3 and re.search(r"\bint\s+\w+\s*\[\s*100\s*\]", code):
        values = [0, 3, -6, 2] if "3整除" in fmt[5] else [5, 3, 9, 4, 2]
        stdin = f"{len(values)}\n" + " ".join(map(str, values)) + "\n"
        if not any(c.stdin.split() == stdin.split() for c in updated):
            updated.append(CaseSpec(name="本机核算·非对称数组", stdin=stdin, expected=_expected(fmt, values)))
    test = test.model_copy(update={"cases": updated})
    payload = json.dumps([c.model_dump() for c in updated], ensure_ascii=False)
    reply = reply[:cases.start("code")] + payload + "\n" + reply[cases.end("code"):]
    return reply.replace(source["code"], code, 1), test
