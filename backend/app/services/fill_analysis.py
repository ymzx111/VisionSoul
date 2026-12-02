"""Local, evidence-backed diagnostics for explicitly numbered code blanks."""
from dataclasses import dataclass
from pathlib import Path
import re
from time import perf_counter
from typing import Literal

from app.core.config import Settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_review import whole_explanation, wrong_explanation
from app.services.python_sandbox import PythonCheck, PythonTest, run_python_sandbox
from app.services.task_experience import retrieve_experiences

Language = Literal["c", "python"]
MAX_BLANKS = 10
MAX_RUNS = 5
MARKER = re.compile(r"/\*\[([1-9]\d{0,2})\]\*/|___([1-9]\d{0,2})___", re.ASCII)
C_ERROR = re.compile(r"^main\.c:(\d+):(\d+):\s+(?:fatal )?error:", re.M)
PYTHON_LINE = re.compile(r'^\s*File "[/\\]*program\.py", line (\d+)', re.M)
CONTROL = re.compile(r"\b(for|while|if|elif|return|scanf|printf|range|def)\b")
POINTER = re.compile(r"\*\s*\(|\b(?:int|char|long|float|double)\s*\*")
IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b", re.ASCII)
KEYWORDS = set("for while if elif else return int char long float double void def in range print scanf printf".split())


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
    explanation: list[str]
    review: list[tuple[str, str]]


def locate(source: str, offset: int) -> tuple[int, int]:
    return source.count("\n", 0, offset) + 1, offset - source.rfind("\n", 0, offset)


def template_blanks(template: str) -> tuple[Blank, ...]:
    blanks = []
    seen = set()
    for match in MARKER.finditer(template):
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


def diagnosis_site(result: PythonCheck, source: str, language: Language) -> tuple[int | None, int | None, bool]:
    if result.status != "failed":
        return None, None, False
    if language == "c":
        if result.phase != "compile":
            return None, None, False
        match = C_ERROR.search(result.stderr)
        if not match:
            return None, None, True
        line, column = int(match[1]), int(match[2])
        rows = source.split("\n")
        if 1 <= line <= len(rows):
            # Clang reports byte columns. Map them back to Unicode character positions.
            column = len(rows[line - 1].encode("utf-8")[:max(0, column - 1)].decode("utf-8", "ignore")) + 1
        return line, column, True
    if re.search(r"^(?:SyntaxError|IndentationError|TabError):", result.stderr, re.M):
        try:
            compile(source, "program.py", "exec", dont_inherit=True)
        except SyntaxError as exc:
            return exc.lineno, exc.offset, True
    lines = PYTHON_LINE.findall(result.stderr)
    return int(lines[-1]) if lines else None, None, False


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


def run_summary(label: str, changes: list[int], result: PythonCheck, elapsed_ms: int):
    return {
        "label": label, "changed": changes, "status": result.status, "phase": result.phase,
        "detail": result.detail, "elapsed_ms": elapsed_ms, "diagnostic": result.stderr[:900],
        "cases": [{"name": row.name, "status": row.status, "stdin": row.stdin[:800],
                   "actual": row.stdout[:1200], "expected": None if row.expected is None else row.expected[:1200],
                   "diagnostic": row.stderr[:800]} for row in result.case_results or ()],
    }


def analyze_fill(settings: Settings, language: Language, template: str, answers: dict[int, str],
                 references: dict[int, str], test: PythonTest, task: str = "") -> FillAnalysis:
    started = perf_counter()
    template = template.replace("\r\n", "\n").replace("\r", "\n")
    blanks = template_blanks(template)
    numbers = {blank.id for blank in blanks}
    if set(answers) != numbers or not set(references) <= numbers:
        raise ValueError("请按模板中的编号填写全部作答，参考答案也须使用已有编号。")
    if any(not value.strip() or MARKER.search(value) for value in answers.values()):
        raise ValueError("作答不能留空或再带编号空位。")
    if any(not value.strip() or MARKER.search(value) for value in references.values()):
        raise ValueError("参考作答不能留空或再带编号空位。")
    # Normalize line endings and preserve indentation and all other characters.
    answers = {key: value.replace("\r\n", "\n").replace("\r", "\n") for key, value in answers.items()}
    references = {key: value.replace("\r\n", "\n").replace("\r", "\n") for key, value in references.items()}
    runs = []

    def run(values, label, changes):
        source, spans = filled_source(template, blanks, values)
        start = perf_counter()
        result = (run_c_sandbox(settings, source, "c", test) if language == "c"
                  else run_python_sandbox(settings, source, test))
        summary = run_summary(label, changes, result, round((perf_counter() - start) * 1000))
        runs.append(summary)
        return result, source, spans

    original, source, spans = run(answers, "原始作答", [])
    line, column, syntax = diagnosis_site(original, source, language)
    located, direct = site_blanks(source, spans, line, column)
    active = original
    base = dict(answers)
    syntax_probe = None
    resolved = None
    if syntax and len(located) == 1:
        number = located[0]
        if number in references and references[number] != answers[number]:
            base[number] = references[number]
            active, probe_source, _ = run(base, "单空编译对照", [number])
            if active.status in {"passed", "mismatch", "ran", "awaiting_input"}:
                resolved, syntax_probe = number, len(runs) - 1
            elif active.status == "failed" and not diagnosis_site(active, probe_source, language)[2] and (
                    active.phase == "run" or PYTHON_LINE.search(active.stderr)):
                resolved, syntax_probe = number, len(runs) - 1

    failures = [index for index, row in enumerate(active.case_results or ()) if row.status in {"mismatch", "failed"}]
    changed_probes = {}
    verified = active.status == "passed"
    can_probe = original.status in {"mismatch", "failed"} and active.status in {"mismatch", "failed"} and (
        not syntax or resolved is not None)
    if can_probe and failures:
        for blank in blanks:
            number = blank.id
            if number not in references or references[number] == base[number] or len(runs) == MAX_RUNS:
                continue
            changed = sorted({number, *([resolved] if resolved is not None else [])})
            test_result, _, _ = run({**base, number: references[number]}, f"空位 {number} 对照", changed)
            observed = test_result.case_results or []
            baseline = active.case_results or []
            if len(observed) != len(baseline):
                continue
            improved = sum(observed[index].status == "passed" for index in failures)
            regressed = any(old.status == "passed" and new.status != "passed" for old, new in zip(baseline, observed))
            if improved and not regressed:
                changed_probes[number] = (len(runs) - 1, improved, test_result.status == "passed")
                verified |= test_result.status == "passed"

    rows = []
    candidate_count = sum(probe[2] for probe in changed_probes.values())
    for blank in blanks:
        number = blank.id
        context, hint, tags = explanation(blank, answers[number], language)
        start, end = spans[number]
        source_line, source_column = locate(source, start)
        last_line, last_column = locate(source, end)
        status, evidence, reason = "coupled", [0], "现有证据不足以单独判定这一空。"
        if original.status == "passed":
            status, reason, hint = "matches", "原作答在所给用例中输出符合预期。", "可增加边界输入再验证。"
        elif syntax and number in located:
            status = "suspect" if direct or number == resolved else "coupled"
            reason = (f"编译诊断指向答入后第 {line} 行第 {column} 列，此处落在本空。"
                      if direct else f"第 {line} 行的编译诊断与本空在同一行，可能涉及相邻语句。")
            if number == resolved:
                evidence.append(syntax_probe)
                reason += " 单独代入本空参考后已能进入运行阶段。"
            hint = "先核对括号、运算符和语句边界，再结合这一行所需的类型检查填写内容。"
        elif number in changed_probes:
            index, count, all_pass = changed_probes[number]
            evidence = [syntax_probe if syntax_probe is not None else 0, index]
            status = "suspect" if all_pass and candidate_count == 1 else "coupled"
            reason = f"在相同输入和其他空位不变的条件下，单独替换该空使 {count} 组失败用例通过。"
            if not all_pass or candidate_count > 1:
                reason += " 仍存在其他可能的改法或空位联动。"
        elif verified and references.get(number) == answers[number]:
            status, evidence = "matches", [next(index for index, item in enumerate(runs) if item["status"] == "passed")]
            reason, hint = "本空与所填参考一致，并在通过用例的对照版本中原样保留。", "可保留本空，先检查已定位的空位。"
        elif not syntax and number in located:
            reason = f"运行异常落在第 {line} 行附近。该空参与当前语句，其上游赋值也需要核对。"
        elif syntax and resolved is None:
            reason = "编译尚未通过，本空没有可用的输出证据。"
        elif failures:
            if syntax_probe is not None:
                evidence.append(syntax_probe)
            reason = "实测有差异。本空的变量或控制条件可能与其他空联动，尚无单空对照足以归因。"
        hits = retrieve_experiences(task, context=blank.context + "\n" + tags)
        rows.append({
            "id": number, "line": blank.line, "column": blank.column,
            "source_line": source_line, "source_column": source_column, "source_end_line": last_line, "source_end_column": last_column,
            "context": blank.context, "status": status, "evidence_runs": evidence,
            "analysis": (context + "。 " if context else "") + reason, "hint": hint,
            "experiences": [{"id": entry.id, "category": entry.category, "reminder": entry.reminder} for entry in hits],
        })
    report = {"status": original.status, "elapsed_ms": round((perf_counter() - started) * 1000),
              "blanks": rows, "runs": runs}
    sample = next((run for run in reversed(runs) if run["status"] == "passed"), runs[0])
    return FillAnalysis(source, original, report, whole_explanation(task, source, sample),
                        wrong_explanation(report, source, answers, references, line))
