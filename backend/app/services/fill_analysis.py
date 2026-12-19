"""Local, evidence-backed diagnostics for explicitly numbered code blanks."""
from dataclasses import dataclass
import json
import re
from time import perf_counter
from typing import Callable, Literal
from uuid import uuid4

from app.core.config import Settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_review import short, whole_outline, wrong_explanation
from app.services.fill_presentation import ReviewSections, compact_review
from app.services.python_sandbox import CaseResult, PythonCheck, PythonTest, run_python_sandbox
from app.services.sandbox_output import visible_output
from app.services.task_experience import retrieve_experiences

Language = Literal["c", "python"]
MAX_BLANKS = 10
MAX_RUNS = 5
MARKER = re.compile(r"/\*\[([1-9]\d{0,2})\]\*/|___([1-9]\d{0,2})___", re.ASCII)
QUOTED = r"""|"(?:\\[\s\S]|[^"\\\r\n])*"?|'(?:\\[\s\S]|[^'\\\r\n])*'?"""
TRIPLE_QUOTED = r"""|("{3}|'{3})(?:\\[\s\S]|(?!\3|\\)[\s\S])*(?:\3|\\?\Z)"""
TEMPLATE_TOKEN = {
    "c": re.compile(MARKER.pattern + QUOTED + r"|/\*[\s\S]*?(?:\*/|\Z)|//(?:\\\r?\n|[^\r\n])*", re.ASCII),
    "python": re.compile(MARKER.pattern + TRIPLE_QUOTED + QUOTED + r"|#[^\r\n]*", re.ASCII),
}
C_ERROR = re.compile(r"^main\.c:(\d+):(\d+):\s+(?:fatal )?error:[^\r\n]*", re.M)
PYTHON_LINE = re.compile(r'^\s*File "[/\\]*program\.py", line (\d+)', re.M)
CONTROL = re.compile(r"\b(for|while|if|elif|return|scanf|printf|range|def)\b")
POINTER = re.compile(r"\*\s*\(|\b(?:int|char|long|float|double)\s*\*")
IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b", re.ASCII)
KEYWORDS = set("for while if elif else return int char long float double void def in range print scanf printf".split())
UNASSESSED = {
    "awaiting_input": "本轮缺少标准输入。补齐输入后再核对空位。",
    "unavailable": "本机沙箱不可用，本轮未验证空位。",
    "busy": "沙箱正在处理其他任务，本轮未验证空位。",
    "ran": "程序已试跑，缺少用来判定正确性的预期输出。",
    "limit": "试跑达到资源上限，本轮不足以判定空位。",
    "awaiting_file": "本轮缺少数据文件，尚未验证空位。",
    "file_unused": "本轮未读取指定数据文件，尚未验证空位。",
}


@dataclass(frozen=True)
class Blank:
    id: int
    start: int
    end: int
    line: int
    column: int
    context: str


@dataclass(frozen=True)
class FillAnalysis:
    source: str
    original: PythonCheck
    report: dict
    outline: list[tuple[str, str]]
    review: list[tuple[str, str]]


def locate(source: str, offset: int) -> tuple[int, int]:
    return source.count("\n", 0, offset) + 1, offset - source.rfind("\n", 0, offset)


def marker_matches(template: str, language: Language = "python"):
    for match in TEMPLATE_TOKEN[language].finditer(template):
        if match[1] or match[2]:
            yield match


def template_blanks(template: str, language: Language = "python") -> tuple[Blank, ...]:
    blanks = []
    seen = set()
    for match in marker_matches(template, language):
        number = int(match[1] or match[2])
        if number in seen:
            raise ValueError(f"空位 {number} 重复，请为每个空使用独立编号。")
        seen.add(number)
        if len(seen) > MAX_BLANKS:
            raise ValueError(f"一次最多解析 {MAX_BLANKS} 个空位。")
        line, column = locate(template, match.start())
        start = template.rfind("\n", 0, match.start()) + 1
        end = template.find("\n", match.end())
        context = template[start:len(template) if end < 0 else end].strip()
        blanks.append(Blank(number, match.start(), match.end(), line, column, context[:240]))
    if not blanks:
        raise ValueError("模板需要至少一个编号空位，例如 /*[1]*/ 或 ___1___。")
    return tuple(blanks)


def filled_source(template: str, blanks: tuple[Blank, ...], answers: dict[int, str]):
    chunks, spans = [], {}
    tail = size = 0
    for blank in blanks:
        prefix, answer = template[tail:blank.start], answers[blank.id]
        chunks.extend((prefix, answer))
        start = size + len(prefix)
        size = start + len(answer)
        spans[blank.id] = (start, size)
        tail = blank.end
    return "".join([*chunks, template[tail:]]), spans


def diagnosis_sites(result: PythonCheck, source: str, language: Language) -> tuple[list[tuple[int, int | None, str]], bool]:
    if result.status != "failed":
        return [], False
    if language == "c":
        if result.phase != "compile":
            return [], False
        rows = source.split("\n")
        sites = []
        for match in C_ERROR.finditer(result.stderr):
            line, column = int(match[1]), int(match[2])
            if not 1 <= line <= len(rows):
                continue
            # Clang reports byte columns. Map them back to Unicode character positions.
            column = len(rows[line - 1].encode("utf-8")[:max(0, column - 1)].decode("utf-8", "ignore")) + 1
            sites.append((line, column, match[0]))
        return sites, True
    syntax = result.phase == "compile" or bool(re.search(r"^(?:SyntaxError|IndentationError|TabError):", result.stderr, re.M))
    if syntax:
        try:
            compile(source, "program.py", "exec", dont_inherit=True)
        except SyntaxError as exc:
            if exc.lineno:
                return [(exc.lineno, exc.offset, f"{type(exc).__name__}: {exc.msg}")], True
    lines = PYTHON_LINE.findall(result.stderr)
    return ([(int(lines[-1]), None, "")] if lines else []), syntax


def site_blanks(source: str, spans: dict[int, tuple[int, int]], line: int | None, column: int | None):
    if line is None or not 1 <= line <= source.count("\n") + 1:
        return [], False
    line_start = sum(len(row) + 1 for row in source.split("\n")[:line - 1])
    if column and column > 0:
        offset = line_start + column - 1
        direct = [number for number, (start, end) in spans.items() if start <= offset < end]
        if direct:
            return direct, True
    same_line = [number for number, (start, end) in spans.items()
                 if locate(source, start)[0] <= line <= locate(source, max(start, end - 1))[0]]
    return same_line, False


def explanation(blank: Blank, answer: str, language: Language):
    source = MARKER.sub(" ", blank.context) + " " + answer
    source = re.sub('"(?:\\\\.|[^"\\\\])*"|\'(?:\\\\.|[^\'\\\\])*\'', " ", source)
    controls = list(dict.fromkeys(CONTROL.findall(source)))
    names = list(dict.fromkeys(name for name in IDENTIFIER.findall(source) if name not in KEYWORDS))[:6]
    tags = []
    if any(word in {"for", "while", "range"} for word in controls):
        tags.append("循环条件")
    if language == "c" and (POINTER.search(source) or "scanf" in controls):
        tags.append("指针")
    if re.search(r"\b(?:round|roundf|Decimal|quantize)\b", source):
        tags.append("舍入")
    context = "；".join(part for part in (
        "当前行涉及 " + "、".join(controls) if controls else "",
        "标识符 " + "、".join(names) if names else "",
    ) if part)
    hint = ("列出循环能访问的首末下标，检查边界是否漏掉最后一次比较或多执行一次。" if "循环条件" in tags
            else "核对这里需要地址还是值、指针类型是否匹配，以及解引用前目标是否有效。" if "指针" in tags
            else "沿这一行检查变量何时赋值、何时读取，并用一组最小输入观察值的变化。")
    return context, hint, " ".join(tags)


def output_difference(actual: str, expected: str) -> dict:
    actual = visible_output(actual).replace("\r\n", "\n").removesuffix("\n")
    expected = expected.replace("\r\n", "\n").removesuffix("\n")
    index = next((i for i, (left, right) in enumerate(zip(actual, expected)) if left != right),
                 min(len(actual), len(expected)))
    line, column = locate(expected, index)

    def context(value: str) -> str:
        def escaped(text: str) -> str:
            return json.dumps(text, ensure_ascii=False)[1:-1]

        start = max(0, index - 18)
        before = ("…" if start else "") + escaped(value[start:index])
        differing = escaped(value[index:index + 1]) if index < len(value) else "输出结束"
        after = escaped(value[index + 1:index + 19]) + ("…" if index + 19 < len(value) else "")
        return f"{before}【{differing}】{after}"

    return {"line": line, "column": column, "actual": context(actual), "expected": context(expected)}


def run_summary(label: str, changes: list[int], result: PythonCheck, elapsed_ms: int):
    def preview(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[:limit] + "…"

    cases = result.case_results or []
    if not cases and result.phase == "run" and result.exit_code is not None and result.status not in {"file_unused", "awaiting_file"}:
        cases = [CaseResult(name="本轮输入", status=result.status, stdin=result.stdin or "", expected=result.expected,
                            stdout=result.stdout, stderr=result.stderr, exit_code=result.exit_code, phase=result.phase)]
    return {
        "label": label, "changed": changes, "status": result.status, "phase": result.phase,
        "detail": result.detail, "elapsed_ms": elapsed_ms, "diagnostic": preview(result.stderr, 900),
        "exit_code": result.exit_code,
        "cases": [{
                   "name": row.name, "status": row.status, "stdin": preview(row.stdin, 800),
                   "actual": preview(row.stdout, 1200), "expected": None if row.expected is None else preview(row.expected, 1200),
                   "diagnostic": preview(row.stderr, 800), "exit_code": row.exit_code,
                   "phase": row.phase or ("run" if row.exit_code is not None else None),
                   "difference": output_difference(row.stdout, row.expected)
                   if row.status == "mismatch" and row.expected is not None else None,
                   **({"raw_expected": preview(row.raw_expected, 1200)} if row.raw_expected is not None else {}),
                   **({"expected_source": row.expected_source} if row.expected_source is not None else {}),
                   **({"verified_expected": preview(row.verified_expected, 1200)} if row.verified_expected is not None else {}),
                   **({"verify_basis": row.verify_basis} if row.verify_basis is not None else {}),
                   **({"conflict_status": row.conflict_status} if row.conflict_status is not None else {}),
                   }
                  for row in cases],
    }


def _isolated_line_changes(before, after):
    """Accept only exact repairs of whole output lines, with all other lines unchanged."""
    fixed = {}
    for i, (old, new) in enumerate(zip(before, after)):
        if old.stdout == new.stdout and old.status == new.status:
            continue
        if old.status != "mismatch" or new.status not in {"passed", "mismatch"} or not old.expected:
            return {}
        left, right, expected = (s.splitlines() for s in (old.stdout, new.stdout, old.expected))
        if len(expected) < 2 or len(left) != len(expected) or len(right) != len(expected):
            return {}
        for j, (a, b, target) in enumerate(zip(left, right, expected)):
            if a == b:
                continue
            if b != target or not b.strip() or max(len(a), len(b)) > 100:
                return {}
            fixed[i, j] = f"用例「{old.name}」第 {j+1} 行从「{a}」变为「{b}」，与预期一致。"
    return fixed


def analyze_fill(settings: Settings, language: Language, template: str, answers: dict[int, str],
                 references: dict[int, str], test: PythonTest, task: str = "", *, max_runs: int = MAX_RUNS,
                 prepare_c: Callable[[str], str] | None = None,
                 provisional_run: Callable[[str], PythonCheck] | None = None, photo_lines=False,
                 video_lines=False,
                 precomputed_corrected: tuple[str, PythonCheck] | None = None) -> FillAnalysis:
    started = perf_counter()
    template = template.replace("\r\n", "\n").replace("\r", "\n")
    blanks = template_blanks(template, language)
    numbers = {blank.id for blank in blanks}
    if set(answers) != numbers or not set(references) <= numbers:
        raise ValueError("请按模板中的编号填写全部作答，参考答案也须使用已有编号。")
    if any(not value.strip() or next(marker_matches(value, language), None) for value in answers.values()):
        raise ValueError("作答不能留空或再带编号空位。")
    if any(not value.strip() or next(marker_matches(value, language), None) for value in references.values()):
        raise ValueError("参考作答不能留空或再带编号空位。")
    # Normalize line endings and preserve indentation and all other characters.
    answers = {key: value.replace("\r\n", "\n").replace("\r", "\n") for key, value in answers.items()}
    references = {key: value.replace("\r\n", "\n").replace("\r", "\n") for key, value in references.items()}
    runs = []

    def run(values, label, compared):
        source, spans = filled_source(template, blanks, values)
        start = perf_counter()
        executable = prepare_c(source) if language == "c" and prepare_c else source
        if not runs and provisional_run:
            label = "暂定试跑"
            result = provisional_run(executable)
        else:
            result = (run_c_sandbox(settings, executable, "c", test) if language == "c"
                      else run_python_sandbox(settings, executable, test))
        changes = sorted(number for number in values if values[number] != answers[number])
        summary = run_summary(label, changes, result, round((perf_counter() - start) * 1000))
        sites, syntax = diagnosis_sites(result, source, language)
        diagnostics = []
        for line, column, message in sites:
            located, direct = site_blanks(source, spans, line, column)
            diagnostics.append({"line": line, "column": column, "message": message,
                                "blanks": located, "direct": direct})
        summary.update(number=len(runs) + 1, compared=compared, diagnostics=diagnostics, syntax=syntax)
        runs.append(summary)
        return result, source, spans

    original, source, spans = run(answers, "原始作答", [])
    sites = runs[0]["diagnostics"]
    syntax = runs[0]["syntax"]
    active = original
    base = dict(answers)
    baseline_index = 0
    compile_probes = {}
    references = dict(references)
    if syntax:
        pending = dict.fromkeys(site["blanks"][0] for site in sites if len(site["blanks"]) == 1)
        for number in pending:
            if len(runs) >= max_runs:
                break
            site_msg = next((site["message"] for site in sites if site["blanks"] == [number]), "")
            replacement = references.get(number)
            if (language == "c" and "expected ';'" in site_msg
                    and (not replacement or replacement.strip() == answers[number].strip() or not replacement.strip().endswith(";"))):
                # 编译明确报缺分号、但参考片段也未带分号时，自动补分号以打通后续逻辑归因。
                replacement = (replacement or answers[number]).rstrip() + ";"
                references[number] = replacement
            if not replacement or replacement == answers[number]:
                continue
            candidate, _, _ = run({**base, number: replacement}, "单空编译对照", [number])
            trial = runs[-1]
            remaining = {item for site in trial["diagnostics"] for item in site["blanks"]}
            compiled = not trial["syntax"] and candidate.status in {"passed", "mismatch", "ran", "awaiting_input", "failed"}
            if compiled or (trial["syntax"] and number not in remaining and remaining.intersection(pending)):
                baseline_index = len(runs) - 1
                compile_probes[number] = baseline_index
                active = candidate
                base[number] = replacement
                if compiled:
                    break

    failures = [index for index, row in enumerate(active.case_results or ()) if row.status in {"mismatch", "failed"}]
    changed_probes = {}
    line_probes = {}
    joint_probe = None
    def _norm_snippet(text: str) -> str:
        # 仅在比较原答与参考是否实质相同时剥离尾部非字符串内单行注释并归一化空白，避免纯空格差异挤占预算。
        cleaned = re.sub(r'(?m)(?<!:)//[^\r\n]*$', '', text) if language == "c" else text
        return re.sub(r"\s+", "", cleaned)

    eligible = [
        blank.id for blank in blanks
        if blank.id in references and _norm_snippet(references[blank.id]) != _norm_snippet(base[blank.id])
    ]
    counterfactual_probes = {}
    # A passing reference program provides a controlled baseline even when the
    # original has several errors on one output line (or never terminates).
    # Revert one blank at a time; only a measured regression locates that blank.
    if (language == "c" and active.status in {"mismatch", "failed", "limit"} and not runs[baseline_index]["syntax"]
            and (len(eligible) == 3 or any(re.match(r"\s*printf\s*\(", answers[n]) and
                 re.findall(r'"[^"]*%[^"]*"', answers[n]) != re.findall(r'"[^"]*%[^"]*"', references[n])
                 for n in eligible) or
                 not any(len((case.expected or "").splitlines()) > 1 for case in test.cases))
            and 2 <= len(eligible) <= 3 and len(runs) + 1 + len(eligible) <= max_runs):
        repaired = {**base, **{number: references[number] for number in eligible}}
        repaired_result, _, _ = run(repaired, "参考组合对照", eligible)
        if repaired_result.status == "passed":
            for number in eligible:
                reverted = {**repaired, number: base[number]}
                result, _, _ = run(reverted, f"空位 {number} 回退对照", [number])
                if result.status in {"mismatch", "failed", "limit"}:
                    counterfactual_probes[number] = len(runs) - 1
    elif (photo_lines and precomputed_corrected is not None
            and (language == "python" or (language == "c" and (video_lines or len(eligible) == 3 or compile_probes)))
            and active.status in {"mismatch", "failed", "limit"}
            and not runs[baseline_index]["syntax"] and 2 <= len(eligible)
            and (len(eligible) <= 3 or language == "python")):
        repaired = {**base, **{number: references[number] for number in eligible}}
        repaired_source, _ = filled_source(template, blanks, repaired)
        reused_check: PythonCheck | None = None
        if precomputed_corrected is not None:
            pre_code, pre_check = precomputed_corrected
            if pre_check.status == "passed":
                try:
                    from app.services.photo_fill import source_tokens, same_c_video_program
                    if language == "c":
                        equivalent = same_c_video_program(repaired_source, pre_code, test)
                    else:
                        equivalent = (source_tokens(repaired_source.rstrip("\r\n") + "\n", "python")
                                      == source_tokens(pre_code.rstrip("\r\n") + "\n", "python"))
                    if equivalent:
                        reused_check = pre_check
                except (SyntaxError, tokenize.TokenError):
                    reused_check = None
        real_used = sum(1 for item in runs if not item.get("reused"))
        targets = eligible
        if language == "python" and reused_check is not None and len(eligible) > 3:
            # Spend scarce reversions on changes to data flow before numeric
            # initializer variants. Unprobed slots remain unverified.
            def priority(number):
                old, new = base[number].strip(), references[number].strip()
                literal = r"([a-zA-Z_]\w*)\s*=\s*[-+]?\d+(?:\s*\*\*\s*\d+)?"
                a, b = re.fullmatch(literal, old), re.fullmatch(literal, new)
                return int(bool(a and b and a[1] == b[1]))
            targets = sorted(eligible, key=priority)[:max(0, max_runs-real_used)]
        needed = (0 if reused_check is not None else 1) + len(targets)
        if real_used + needed <= max_runs:
            if reused_check is not None:
                repaired_result = reused_check
                runs.append({
                    **run_summary("参考组合对照（复用修正版）", eligible, reused_check, 0),
                    "number": len(runs) + 1, "syntax": False, "diagnostics": [],
                    "compared": list(targets), "reused": True,
                })
            else:
                repaired_result, _, _ = run(repaired, "参考组合对照", eligible)
            if repaired_result.status == "passed":
                for number in targets:
                    reverted = {**repaired, number: base[number]}
                    result, _, _ = run(reverted, f"空位 {number} 回退对照", [number])
                    if result.status in {"mismatch", "failed", "limit"}:
                        counterfactual_probes[number] = len(runs) - 1
    limit_probes = {}
    if language == "python":
        limit_ready = (
            baseline_index > 0
            or any(row.status == "limit" and not (row.stdout or "").strip() for row in (active.case_results or ()))
            or (not (active.case_results or ()) and not (active.stdout or "").strip())
        )
    else:
        has_limit_stdout = bool((active.stdout or "").strip()) or any(
            bool((row.stdout or "").strip()) for row in (active.case_results or ())
        )
        limit_ready = baseline_index > 0 or not has_limit_stdout
    real_runs_now = sum(1 for item in runs if not item.get("reused"))
    if (not counterfactual_probes and not video_lines and active.status == "limit"
            and limit_ready
            and not runs[baseline_index]["syntax"] and real_runs_now < max_runs):
        # 触发无输出死循环/无限递归超时（或修完编译错后超限）时，在剩余预算内逐空替换以实证摆脱超限的空位。
        for number in eligible[:max_runs - real_runs_now]:
            test_result, _, _ = run({**base, number: references[number]}, f"空位 {number} 超限对照", [number])
            if test_result.status in {"passed", "mismatch"} and not runs[-1]["syntax"]:
                limit_probes[number] = len(runs) - 1
    if (not counterfactual_probes and failures and active.status in {"mismatch", "failed"}
            and not runs[baseline_index]["syntax"] and len(runs) < max_runs):
        remaining = max_runs - len(runs)
        reserve = int(len(eligible) >= 2 and remaining >= 3)
        multiline = (photo_lines or language == "c") and any(
            len((case.expected or "").splitlines()) > 1 for case in test.cases)
        if photo_lines and multiline and len(eligible) >= 3:
            reserve = 0
            eligible.sort(key=lambda n: not re.search(r"==|!=|[<>]", base[n]))
        failed_singles = []
        effective_singles = []
        for number in eligible[:remaining - reserve]:
            test_result, _, _ = run({**base, number: references[number]}, f"空位 {number} 对照", [number])
            if test_result.status in {"failed", "mismatch"}:
                failed_singles.append(number)
                before = [(row.status, row.stdout, row.exit_code) for row in active.case_results or []]
                after = [(row.status, row.stdout, row.exit_code) for row in test_result.case_results or []]
                if before != after:
                    effective_singles.append(number)
            observed = test_result.case_results or []
            baseline = active.case_results or []
            if runs[-1]["syntax"] or len(observed) != len(baseline):
                continue
            recovered = {index for index in failures if observed[index].status == "passed"}
            regressed = any(old.status == "passed" and new.status != "passed" for old, new in zip(baseline, observed))
            if recovered and not regressed:
                changed_probes[number] = (len(runs) - 1, recovered, test_result.status == "passed")
            if multiline and not regressed and (fixed := _isolated_line_changes(baseline, observed)):
                line_probes[number] = (len(runs) - 1, fixed)
        if len(failed_singles) >= 2 and len(runs) < max_runs:
            group = effective_singles if len(effective_singles) >= 2 else failed_singles
            group = group[:3]
            combined = {**base, **{number: references[number] for number in group}}
            test_result, _, _ = run(combined, "双空组合对照" if len(group) == 2 else "多空组合对照", group)
            if test_result.status == "passed":
                joint_probe = len(runs) - 1

    rows = []
    unique_lines = {n: (index, text) for n, (index, fixes) in line_probes.items()
                    for key, text in fixes.items()
                    if sum(key in other for _, other in line_probes.values()) == 1}
    # A passing pair confirms the group, but cannot erase disjoint single-slot
    # evidence. Require every member to repair separate output lines with no regressions.
    independent_group = False
    if joint_probe is not None and (video_lines or language == "c"):
        group = runs[joint_probe]["compared"]
        if all(n in unique_lines for n in group):
            fixes = [set(line_probes[n][1]) for n in group]
            independent_group = sum(map(len, fixes)) == len(set().union(*fixes))
    passing = next((index for index, item in enumerate(runs) if item["status"] == "passed"), None)
    unique_recoveries = {number: probe[1] - set().union(*(other[1] for key, other in changed_probes.items() if key != number))
                         for number, probe in changed_probes.items()}
    for blank in blanks:
        number = blank.id
        context, hint, tags = explanation(blank, answers[number], language)
        start, end = spans[number]
        source_line, source_column = locate(source, start)
        last_line, last_column = locate(source, end - 1)
        comparison_runs = [index for index, item in enumerate(runs) if number in item["compared"]]
        blank_sites = [site for site in sites if number in site["blanks"]]
        supporting_run = None
        status, evidence, reason = "not_compared", [0], "本空尚未与参考片段做对照。"
        if original.status == "passed":
            status, reason, hint = "matches", "原作答在所给用例中输出符合预期。", "可增加边界输入再验证。"
        elif number in counterfactual_probes:
            supporting_run = counterfactual_probes[number]
            status = "suspect"
            reason = "参考组合已通过；只将本空退回原答后，同组用例再次失败，说明本空原答对失败有独立影响。"
            hint = f"将 {short(answers[number])} 改为 {short(references[number])} 后复验。"
        elif number in limit_probes:
            supporting_run = limit_probes[number]
            status = "suspect"
            reason = "原答触发运行资源上限（如死循环）；单独替换本空后程序已能正常结束，实测证明本空导致超限。"
            hint = f"将 {short(answers[number])} 改为 {short(references[number])} 后复验。"
        elif original.status in UNASSESSED:
            status = original.status
            reason = hint = UNASSESSED[status]
        elif syntax and blank_sites:
            same_as_ref = (
                number in references
                and _norm_snippet(answers[number]) == _norm_snippet(references[number])
            )
            if same_as_ref and number not in compile_probes:
                status = "unresolved"
                reason = "编译诊断落在本空附近，但本空原答与参考一致，报错可能来自空位外的括号或相邻语句。"
                hint = "先核对空位外缺失的括号、分号或函数边界。"
            else:
                status = "suspect" if any(site["direct"] for site in blank_sites) or number in compile_probes else "unresolved"
                reason = " ".join(
                    f'编译诊断指向答入后第 {site["line"]} 行第 {site["column"]} 列，此处落在本空。'
                    if site["direct"] else f'第 {site["line"]} 行的编译诊断与本空在同一行，可能涉及相邻语句。'
                    for site in blank_sites)
                if number in compile_probes:
                    supporting_run = compile_probes[number]
                    probe = runs[supporting_run]
                    reason += (" 对照后本空的诊断未再出现，仍有其他编译错误。" if probe["syntax"]
                               else " 单独代入本空参考后已能进入运行阶段。")
                hint = "先核对括号、运算符和语句边界，再结合这一行所需的类型检查填写内容。"
        elif number in changed_probes and unique_recoveries[number]:
            supporting_run = changed_probes[number][0]
            recovered = unique_recoveries[number]
            status = "suspect"
            reason = "其他空位保持不变，单独替换本空使 " + "、".join(runs[supporting_run]["cases"][index]["name"] for index in sorted(recovered)) + " 从失败变为通过，未破坏原已通过的用例。"
            hint = f"本空对列出的用例有独立影响，建议将 {short(answers[number])} 改为 {short(references[number])} 后复验。"
        elif number in unique_lines and (joint_probe is None or
                                        (independent_group and number in runs[joint_probe]["compared"])):
            supporting_run, reason = unique_lines[number]
            status = "line_fixed"
            hint = "单改本空恢复了对应输出行，其他输出仍需分别检查。"
        elif joint_probe is not None and number in runs[joint_probe]["compared"]:
            supporting_run = joint_probe
            status = "coupled"
            reason = "组合中的空分别替换后均未通过，同一组用例一起替换后通过。该组合有效，逐空作用与组合是否最小仍待确认。"
            hint = "对照本组参考片段与原作答，检查这些空如何一起影响结果。"
        elif number in changed_probes:
            index, recovered, all_pass = changed_probes[number]
            supporting_run = index
            evidence = [baseline_index, index]
            status = "unresolved"
            reason = f"在相同输入和其他空位不变的条件下，单独替换该空使 {len(recovered)} 组失败用例通过。其他被测空位也能修复相同用例，当前证据无法唯一归因。"
        elif passing is not None and references.get(number) == answers[number]:
            status, evidence = "matches", [passing]
            reason, hint = "本空与所填参考一致，并在通过用例的对照版本中原样保留。", "可保留本空，先检查已定位的空位。"
        elif blank_sites:
            status = "unresolved" if comparison_runs else "not_compared"
            reason = f'运行异常落在第 {blank_sites[0]["line"]} 行附近。该空参与当前语句，其上游赋值也需要核对。'
        elif syntax and runs[baseline_index]["syntax"]:
            reason = "编译尚未通过，本空没有可用的输出证据。"
        elif failures:
            status = "unresolved" if comparison_runs else "not_compared"
            evidence.append(baseline_index)
            failure = "程序运行失败" if active.status == "failed" else "实际输出与预期不符"
            reason = ("已替换参考，现有对照不足以判定本空。" if comparison_runs
                      else f"{failure}，本空尚未做对照。")
        hits = retrieve_experiences(task, context=blank.context + "\n" + tags)
        classification = "unverified"
        if status == "matches":
            classification = "matches"
        elif number in compile_probes or number in counterfactual_probes or number in limit_probes or status == "line_fixed":
            classification = "located"
        elif number in changed_probes and unique_recoveries[number] and status == "suspect":
            classification = "located"
        elif status == "suspect" and (any(site["direct"] for site in blank_sites) or
                                      (supporting_run is not None and runs[supporting_run]["status"] == "passed")):
            classification = "located"
        elif blank_sites or supporting_run is not None or comparison_runs:
            classification = "candidate"
        if classification == "located" and supporting_run is not None and runs[supporting_run]["status"] == "passed":
            hint = f"试将本空改为 {short(references[number], 60)}，再用本轮用例复验。"
        rows.append({
            "id": number, "answer": answers[number], "line": blank.line, "column": blank.column,
            "source_line": source_line, "source_column": source_column, "source_end_line": last_line, "source_end_column": last_column,
            "context": blank.context, "status": status, "classification": classification,
            "evidence_runs": sorted(set(evidence + comparison_runs)),
            "comparison_runs": comparison_runs,
            "supporting_run": supporting_run,
            "line_evidence": reason if status == "line_fixed" else "",
            "attribution": ("line" if status == "line_fixed" else
                            "single" if (number in counterfactual_probes or
                                         (number in changed_probes and unique_recoveries[number] and classification == "located"))
                            else "combination" if status == "coupled" else classification),
            "recovered_cases": sorted(changed_probes[number][1]) if number in changed_probes else [],
            "counterfactual": number in counterfactual_probes,
            "related_blanks": runs[joint_probe]["compared"] if status == "coupled" else [],
            "analysis": (context + "。 " if context else "") + reason, "hint": hint,
            "experiences": [{"id": entry.id, "category": entry.category, "reminder": entry.reminder} for entry in hits],
        })
    report = {"submission": {"id": uuid4().hex, "language": language},
              "status": original.status, "elapsed_ms": round((perf_counter() - started) * 1000),
              "blanks": rows, "runs": runs}
    return FillAnalysis(source, original, report, whole_outline(task, source),
                        ReviewSections(wrong_explanation(report, source, answers, references),
                                       compact_review(report, source, references)))
