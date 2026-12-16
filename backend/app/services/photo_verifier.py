"""On-demand independent Python verifier executed strictly inside the WASI sandbox."""
import ast
import json
import math
import re
from typing import Any

from app.core.config import Settings
from app.services.fill_analysis import MAX_RUNS
from app.services.python_sandbox import CaseSpec, PythonTest, _run_once
from app.services.source_files import FENCE_BLOCK

VERIFIER_LANGUAGE = "visionsoul-verifier"
MAX_VERIFIER_CODE_LENGTH = 4000
MAX_VERIFIER_OUTPUT_LENGTH = 2048
_RESULT_PREFIX = "__VS_VERIFIER_JSON__"
_UNCLOSED_VERIFIER = re.compile(r"^[ \t]*`{3,}[ \t]*visionsoul-verifier[ \t]*\n[\s\S]*\Z", re.M | re.I)
_FORBIDDEN_IMPORTS = frozenset({
    "os", "subprocess", "socket", "http", "urllib", "pathlib", "shutil",
    "ctypes", "importlib", "multiprocessing", "threading", "signal", "fcntl", "ssl", "ftplib",
})
_FORBIDDEN_CALLS = frozenset({
    "open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
})
_NUM_TOKEN = re.compile(r"-?\d+(?:\.\d+)?")


def strip_verifier_blocks(reply: str) -> str:
    """从回复文本中移除所有 visionsoul-verifier 围栏块，避免干扰主源码解析或展示给用户。"""
    normalized = reply.replace("\r\n", "\n")
    blocks = [b for b in FENCE_BLOCK.finditer(normalized) if b["language"].lower() == VERIFIER_LANGUAGE]
    if blocks:
        parts = []
        cursor = 0
        for block in blocks:
            parts.append(normalized[cursor:block.start()])
            cursor = block.end()
        parts.append(normalized[cursor:])
        normalized = "".join(parts)
    if _UNCLOSED_VERIFIER.search(normalized):
        normalized = _UNCLOSED_VERIFIER.sub("", normalized)
    return normalized


def _validate_verifier_ast(code: str) -> str | None:
    """静态检查验证脚本语法与安全边界，拒绝文件/网络/动态执行。"""
    if not code or not code.strip():
        return "empty"
    if len(code) > MAX_VERIFIER_CODE_LENGTH:
        return "too_long"
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return "syntax_error"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in _FORBIDDEN_IMPORTS:
                    return f"forbidden_import:{root}"
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".", 1)[0]
            if root in _FORBIDDEN_IMPORTS:
                return f"forbidden_import:{root}"
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                return f"forbidden_call:{node.func.id}"
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_CALLS:
                return f"forbidden_attr:{node.func.attr}"
    return None


def split_verifier_block(reply: str) -> tuple[str, str | None, str | None]:
    """剥离并校验唯一的 visionsoul-verifier 块；重复、截断或非法时仅放弃核验，不影响主解。"""
    normalized = reply.replace("\r\n", "\n")
    blocks = [b for b in FENCE_BLOCK.finditer(normalized) if b["language"].lower() == VERIFIER_LANGUAGE]
    clean = strip_verifier_blocks(normalized)
    if not blocks:
        if clean != normalized:
            return clean, None, "truncated"
        return reply, None, None
    if len(blocks) > 1:
        return clean, None, "duplicate_blocks"
    code = blocks[0]["code"].strip()
    invalid = _validate_verifier_ast(code)
    if invalid:
        return clean, None, invalid
    return clean, code, None


def _norm_c_snippet(text: str) -> str:
    cleaned = re.sub(r"(?m)(?<!:)//[^\r\n]*$", "", text or "")
    return re.sub(r"\s+", "", cleaned)


def has_verifier_budget(fill: Any, *, max_runs: int = MAX_RUNS) -> tuple[bool, int]:
    """确认在保留原答、修正版及逐空对照预算后，是否仍有至少 1 次空余预算供独立验证程序使用。"""
    if fill is None or not getattr(fill, "answers", None):
        return max_runs >= 3, 0
    answers = fill.answers or {}
    references = fill.references or {}
    diff_count = sum(
        1 for slot, ans in answers.items()
        if slot in references and _norm_c_snippet(ans) != _norm_c_snippet(references[slot])
    )
    # 至少保留：原答(1) + 修正版(1) + diff_count 次对照；确认有余量才允许占 1 次。
    needed = 2 + diff_count
    return (needed + 1 <= max_runs), diff_count


def _build_batch_wrapper(verifier_code: str) -> str:
    """构造在单一 WASI 沙箱进程内批量执行全部待核验输入的受限包装脚本。"""
    encoded_code = json.dumps(verifier_code, ensure_ascii=False)
    return (
        "import io, json, sys\n"
        f"_VERIFIER_SRC = {encoded_code}\n"
        "_raw = sys.stdin.read()\n"
        "_inputs = json.loads(_raw) if _raw.strip() else []\n"
        "_outputs = []\n"
        "_orig_in, _orig_out = sys.stdin, sys.stdout\n"
        "for _item in _inputs:\n"
        "    _buf_in = io.StringIO(str(_item))\n"
        "    _buf_out = io.StringIO()\n"
        "    sys.stdin, sys.stdout = _buf_in, _buf_out\n"
        "    try:\n"
        "        _ns = {'__name__': '__main__'}\n"
        "        exec(compile(_VERIFIER_SRC, 'verifier.py', 'exec'), _ns, _ns)\n"
        "        _outputs.append({'ok': True, 'stdout': _buf_out.getvalue()})\n"
        "    except Exception as _exc:\n"
        "        _outputs.append({'ok': False, 'error': type(_exc).__name__})\n"
        "    finally:\n"
        "        sys.stdin, sys.stdout = _orig_in, _orig_out\n"
        f"print({_RESULT_PREFIX!r} + json.dumps({{'outputs': _outputs}}, ensure_ascii=False))\n"
    )


def _format_like(template_num: str, raw_val: str) -> str | None:
    """按原预期数值槽位的格式（整数或固定小数位）校验并格式化验证程序输出的数值。"""
    try:
        val = float(raw_val)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    if "." in template_num:
        decimals = len(template_num.split(".", 1)[1])
        return f"{val:.{decimals}f}"
    if "." in raw_val:
        if not val.is_integer():
            return None
        return str(int(val))
    return str(int(raw_val))


def _map_verifier_output(original_expected: str, verifier_stdout: str) -> str | None:
    """保守地将验证程序输出映射到原预期格式，保留原提示语和标签；无法可靠对应则返回 None。"""
    if not verifier_stdout or len(verifier_stdout) > MAX_VERIFIER_OUTPUT_LENGTH:
        return None
    if re.search(r"\b(?:nan|inf|-inf)\b", verifier_stdout, re.I):
        return None
    orig_strip = original_expected.strip()
    ver_strip = verifier_stdout.strip()
    if not ver_strip:
        return None
    # 1. 完全一致
    if orig_strip == ver_strip:
        return original_expected

    # 2. 纯数值/数值列表输出 -> 仅当数值槽位数量严格一一对应时替换
    non_num_residual = re.sub(r"[-+]?\d+(?:\.\d+)?|[\s,，;；\[\]()（）]", "", ver_strip)
    if not non_num_residual:
        ver_nums = _NUM_TOKEN.findall(ver_strip)
        orig_matches = list(_NUM_TOKEN.finditer(original_expected))
        if ver_nums and len(ver_nums) == len(orig_matches):
            parts = []
            cursor = 0
            for match, new_raw in zip(orig_matches, ver_nums):
                formatted = _format_like(match.group(0), new_raw)
                if formatted is None:
                    return None
                parts.append(original_expected[cursor:match.start()])
                parts.append(formatted)
                cursor = match.end()
            parts.append(original_expected[cursor:])
            result = "".join(parts)
            return result if len(result) <= 4096 else None

    # 3. 逐行标签结构一致，仅数值不同
    orig_lines = original_expected.splitlines(keepends=True)
    ver_lines = verifier_stdout.splitlines(keepends=True)
    if len(orig_lines) == len(ver_lines) and orig_lines:
        rebuilt = []
        for o_line, v_line in zip(orig_lines, ver_lines):
            o_text = o_line.rstrip("\r\n")
            v_text = v_line.rstrip("\r\n")
            eol = o_line[len(o_text):]
            if o_text == v_text:
                rebuilt.append(o_line)
                continue
            o_skeleton = _NUM_TOKEN.sub("<NUM>", o_text)
            v_skeleton = _NUM_TOKEN.sub("<NUM>", v_text)
            if o_skeleton != v_skeleton:
                return None
            o_nums = list(_NUM_TOKEN.finditer(o_text))
            v_nums = _NUM_TOKEN.findall(v_text)
            if len(o_nums) != len(v_nums):
                return None
            line_parts = []
            cur = 0
            for m, nr in zip(o_nums, v_nums):
                fmt = _format_like(m.group(0), nr)
                if fmt is None:
                    return None
                line_parts.append(o_text[cur:m.start()])
                line_parts.append(fmt)
                cur = m.end()
            line_parts.append(o_text[cur:] + eol)
            rebuilt.append("".join(line_parts))
        result = "".join(rebuilt)
        return result if len(result) <= 4096 else None

    return None


def run_verifier_for_cases(
    settings: Settings,
    verifier_code: str | None,
    test: PythonTest,
    fill: Any = None,
    *,
    max_runs: int = MAX_RUNS,
    skip_reason: str | None = None,
) -> tuple[PythonTest, int, dict]:
    """对缺可靠预期的模型自拟用例，在 WASI 沙箱内做单次受限批处理核验。"""
    meta: dict[str, Any] = {
        "present": bool(verifier_code or skip_reason),
        "triggered": False,
        "budget_used": 0,
        "skipped_reason": skip_reason,
        "checked_cases": 0,
        "corrected_cases": 0,
        "aligned_cases": 0,
        "unmapped_cases": 0,
    }
    if not verifier_code or not test.cases or test.approved_file:
        return test, 0, meta

    pending_indices = [
        idx for idx, case in enumerate(test.cases)
        if (case.expected_source in {None, "model"}) and case.expected is not None
    ]
    if not pending_indices:
        meta["skipped_reason"] = "already_verified"
        return test, 0, meta

    ok_budget, diff_count = has_verifier_budget(fill, max_runs=max_runs)
    meta["diff_count"] = diff_count
    if not ok_budget:
        meta["skipped_reason"] = "budget"
        return test, 0, meta

    batch_inputs = [test.cases[idx].stdin for idx in pending_indices]
    wrapper = _build_batch_wrapper(verifier_code)
    meta["triggered"] = True
    meta["budget_used"] = 1
    check = _run_once(
        settings,
        wrapper,
        json.dumps(batch_inputs, ensure_ascii=False),
        expected=None,
        approved_file=None,
    )
    meta["sandbox_status"] = check.status
    if check.status != "ran" or _RESULT_PREFIX not in (check.stdout or ""):
        meta["skipped_reason"] = f"sandbox_{check.status}"
        return test, 1, meta

    payload_line = next(
        (line for line in reversed(check.stdout.splitlines()) if line.startswith(_RESULT_PREFIX)),
        None,
    )
    if not payload_line:
        meta["skipped_reason"] = "invalid_output"
        return test, 1, meta
    try:
        parsed = json.loads(payload_line[len(_RESULT_PREFIX):])
        outputs = parsed.get("outputs")
        if not isinstance(outputs, list) or len(outputs) != len(pending_indices):
            meta["skipped_reason"] = "count_mismatch"
            return test, 1, meta
    except (ValueError, TypeError):
        meta["skipped_reason"] = "json_error"
        return test, 1, meta

    updated_cases: list[CaseSpec] = list(test.cases)
    for idx, item in zip(pending_indices, outputs):
        case = updated_cases[idx]
        if not isinstance(item, dict) or not item.get("ok"):
            meta["unmapped_cases"] += 1
            continue
        mapped = _map_verifier_output(case.expected or "", str(item.get("stdout", "")))
        if mapped is None:
            meta["unmapped_cases"] += 1
            continue
        meta["checked_cases"] += 1
        raw = case.raw_expected if case.raw_expected is not None else case.expected
        same = mapped == (case.expected or "")
        if same:
            meta["aligned_cases"] += 1
            updated_cases[idx] = case.model_copy(update={
                "raw_expected": raw,
                "expected_source": "verifier_assisted",
                "verified_expected": mapped,
                "verify_basis": "独立验证程序(WASI)复核一致（辅助证据）",
                "conflict_status": "aligned",
            })
        else:
            meta["corrected_cases"] += 1
            updated_cases[idx] = case.model_copy(update={
                "expected": mapped,
                "raw_expected": raw,
                "expected_source": "verifier_assisted",
                "verified_expected": mapped,
                "verify_basis": "独立验证程序(WASI)核算纠正（辅助证据）",
                "conflict_status": "corrected",
            })
    return test.model_copy(update={"cases": updated_cases}), 1, meta
