"""Render local fill-analysis evidence for the desktop reader."""
import re


RUN_LABELS = {"failed": "失败", "mismatch": "输出不符", "passed": "通过", "ran": "仅试跑",
              "awaiting_input": "缺输入", "limit": "达到资源上限", "busy": "沙箱忙", "unavailable": "沙箱不可用",
              "awaiting_file": "缺数据文件", "file_unused": "未读取数据文件"}
SYMBOL = re.compile(r"\b[A-Za-z_]\w*\b", re.ASCII)
STRUCTURE = {"int", "long", "char", "void", "float", "double", "for", "while", "if", "return", "scanf", "printf",
             "else", "print", "range", "in", "def", "input", "main", "d", "n"}
LOOP_LIMIT = re.compile(r"([A-Za-z_]\w*)\s*(<=|<)\s*(\d{1,6})")
INPUT = re.compile(r"\b(?:scanf|input)\s*\(|\b(?:sys\.)?stdin\b")
OUTPUT = re.compile(r"\b(?:printf|print|puts)\s*\(|\b(?:sys\.)?stdout\b")


def short(value: str | None, limit: int = 180) -> str:
    if value is None:
        return "（未提供）"
    content = value.strip().replace("\n", " ↵ ")
    return (content[:limit] + "…" if len(content) > limit else content) or "（空）"


def shown_line(lines: list[str], number: int) -> str:
    return f"第 {number} 行 `{short(lines[number - 1])}`"


def diagnostic_line(diagnostic: str) -> str:
    rows = diagnostic.splitlines()
    return next((row.strip() for row in rows if re.search(r"\berror:|^\w*Error:", row)),
                next((row.strip() for row in rows if row.strip()), ""))


def evidence_text(runs: list[dict]) -> str:
    def result_lines(case: dict) -> str:
        phase = {"compile": "编译阶段", "run": "运行阶段"}.get(case["phase"], "")
        exit_code = f'退出码 {case["exit_code"]}' if case["exit_code"] not in {None, 0} else ""
        facts = [case["name"], *filter(None, (phase, exit_code)), f'输入 {short(case["stdin"])}',
                 f'预期 {short(case["expected"])}', f'实际 {short(case["actual"])}']
        if case["diagnostic"]:
            facts.append(diagnostic_line(case["diagnostic"]))
        text = "｜".join(facts)
        if diff := case["difference"]:
            text += (f'\n首个差异（第 {diff["line"]} 行第 {diff["column"]} 列）'
                     f'\n预期片段 {diff["expected"]}\n实际片段 {diff["actual"]}')
        return text

    blocks = []
    for run in runs:
        changes = " ".join(f"[{number}]" for number in run["changed"])
        heading = f'试跑 {run["number"]} · {run["label"]}'
        if changes:
            heading += f"（替换 {changes}）"
        if run["syntax"]:
            diagnostics = []
            for site in run["diagnostics"]:
                if site["direct"]:
                    location = f'（对应空位 [{site["blanks"][0]}]）'
                elif site["blanks"]:
                    location = "（同一行候选 " + " ".join(f"[{number}]" for number in site["blanks"]) + "）"
                else:
                    location = ""
                diagnostics.append(f'{site["message"]}{location}')
            detail = "\n".join(diagnostics) or diagnostic_line(run["diagnostic"]) or run["detail"]
            blocks.append(f"{heading} · 编译阶段\n{detail}")
        elif run["cases"]:
            cases = "\n".join(result_lines(case) for case in run["cases"])
            blocks.append(f'{heading} · {RUN_LABELS.get(run["status"], run["status"])}\n{cases}')
        else:
            blocks.append(f'{heading}：{run["detail"]}')
    return "\n\n".join(blocks)


def neighbors(lines: list[str], first: int, last: int) -> tuple[str, str]:
    names = set(SYMBOL.findall("\n".join(lines[first - 1:last]))) - STRUCTURE

    def pick(numbers):
        visible = [number for number in numbers if lines[number - 1].strip().strip("{}; ")
                   and not lines[number - 1].lstrip().startswith(("#", "//"))]
        related = [number for number in visible if names.intersection(SYMBOL.findall(lines[number - 1]))]
        nearby = visible[:1] + [number for number in related if number not in visible[:1]][:1]
        return "，".join(shown_line(lines, number) for number in sorted(nearby))

    return pick(range(first - 1, max(0, first - 9), -1)), pick(range(last + 1, min(len(lines) + 1, last + 9)))


def loop_change(line: str, answer: str, reference: str) -> tuple[str, str, str] | None:
    original = LOOP_LIMIT.fullmatch(answer.strip())
    target = LOOP_LIMIT.fullmatch(reference.strip())
    if not original or not target or original[1] != target[1]:
        return None
    name = re.escape(original[1])
    if not re.search(rf"\bfor\s*\(\s*(?:int\s+)?{name}\s*=\s*0\s*;[^;]+;\s*(?:\+\+{name}|{name}\+\+)\s*\)", line):
        return None
    before = int(original[3]) + (original[2] == "<=")
    after = int(target[3]) + (target[2] == "<=")
    if before == after:
        return None
    counter = original[1]
    difference = f"{counter} = {min(before, after)}"
    if before < after:
        return counter, "循环上界偏小", f"{counter} 从 0 递增。到 {difference} 时，原条件已经为假，对照条件仍为真。"
    return counter, "循环上界偏大", f"{counter} 从 0 递增。到 {difference} 时，原条件仍为真，对照条件已经为假。"


def single_change(line: str, answer: str, reference: str) -> tuple[str, str] | None:
    """Explain simple changes without inferring a trace from stdin."""
    output = r'printf\s*\(\s*("(?:\\.|[^"\\])*")\s*,\s*([A-Za-z_]\w*)\s*\)\s*;?'
    old_print = re.fullmatch(output, answer.strip())
    new_print = re.fullmatch(output, reference.strip())
    if old_print and new_print and old_print[1] == new_print[1] and old_print[2] != new_print[2]:
        return "输出变量选错", (f"这条 printf 读取的是 `{old_print[2]}` 的值。"
                               f"保持输出格式不变，将参数换成 `{new_print[2]}` 才能输出对应的值。")
    condition = r"([A-Za-z_]\w*)\s*([<>])\s*(-?(?:0|[1-9]\d{0,8}))"
    old = re.fullmatch(condition, answer.strip())
    new = re.fullmatch(condition, reference.strip())
    if (old and new and old.groups()[:2] == new.groups()[:2]
            and re.search(rf"\bif\s*\(\s*{re.escape(answer.strip())}\s*\)", line)):
        name, op, bound = old.groups()
        if (op == "<" and int(new[3]) > int(bound)) or (op == ">" and int(new[3]) < int(bound)):
            increment = re.search(rf"\bif\s*\(\s*{re.escape(answer.strip())}\s*\)\s*\+\+(\w+)\s*;", line)
            action = f"`{increment[1]}` 不会加 1" if increment else "程序会跳过这个分支"
            return "判断条件漏掉边界值", (
                f"当 {name} = {bound} 时，`{answer.strip()}` 不成立，{action}。"
                f"改为 `{reference.strip()}` 后，该值满足条件。")
    update = re.search(rf"\b(\w+)\s*\+=\s*{re.escape(answer.strip())}\s*;", line)
    if update and reference.strip() == "1" and re.fullmatch(r"[2-9]|[1-9]\d{1,8}", answer.strip()):
        return "累加步长过大", (
            f"每执行一次这条语句，`{update[1]}` 就增加 {answer.strip()}，"
            f"比参考写法多加了 {int(answer) - 1}。改为 `{update[1]} += 1` 后每次只加 1。")
    return None


def _runtime_cause(case):
    """Explain diagnostic evidence, never infer an exception from empty stdout."""
    if case.get("status") != "failed" or case.get("phase") != "run":
        return ""
    diagnostic = (case.get("diagnostic") or "").strip().splitlines()
    error = diagnostic[-1] if diagnostic else ""
    for pattern, cause in (
        (r"^ZeroDivisionError:|integer divide by zero", "除法或取余时除数为 0，运算无法继续"),
        (r"^IndexError: .*index out of range", "下标越界，访问的位置不在当前序列范围内"),
        (r"^RecursionError:", "递归层数超限，请检查终止条件和每次调用是否接近它"),
        (r"^KeyError:", "查找的键不存在，请核对写入和读取使用的键"),
        (r"^UnboundLocalError:", "局部变量在赋值前就被读取，请检查是否有分支跳过了赋值"),
        (r"^NameError:", "读取了未定义的名称，请检查拼写和作用域"),
        (r"^ValueError: invalid literal for int", "输入内容不能按当前进制转换为整数"),
        (r"^EOFError:", "程序仍在读取数据，但本组输入已用完"),
        (r"out of bounds memory access", "访问超出沙箱内存范围，请核对下标和指针位置"),
    ):
        if re.search(pattern, error):
            return cause
    code = case.get("exit_code")
    return f"程序以退出码 {code} 提前结束" if code not in (None, 0) else "程序在运行阶段异常结束"


def recovery_text(row: dict, runs: list[dict], *, compact=False, runtime_only=False) -> str:
    index = row["supporting_run"]
    probe = runs[index]
    if row.get("counterfactual"):
        passed = next((run for run in reversed(runs[:index]) if run["status"] == "passed"
                       and row["id"] in run["changed"]), None)
        if passed is None:
            return ""
        failed = next((case for case in probe["cases"] if case["status"] in {"mismatch", "failed", "limit"}), None)
        if failed is None:
            return ""
        detail = (f"实际输出 `{short(failed['actual'], 60)}`，预期 `{short(failed['expected'], 60)}`"
                  if failed.get("expected") is not None and failed["status"] == "mismatch"
                  else "运行失败或达到资源上限")
        return f"参考组合通过；单独退回这一空后，用例「{failed['name']}」{detail}。"
    # A logic probe may start from an already repaired compilation baseline.
    base_changes = set(probe["changed"]) - {row["id"]}
    base = next(run for run in reversed(runs[:index]) if set(run["changed"]) == base_changes)
    changes = []
    for i in row["recovered_cases"]:
        before, after = base["cases"][i], probe["cases"][i]
        old, new = short(before["actual"], 60), short(after["actual"], 60)
        if cause := _runtime_cause(before):
            output = f"输出「{new}」，" if after["actual"].strip() else ""
            message = f'用例「{after["name"]}」中，{cause}。只改这一空后，{output}本组通过。'
            if compact:
                return message
            changes.append(message)
            continue
        if runtime_only:
            continue
        if compact and old != new:
            return f"输出从 `{old}` 变为 `{new}`。"
        change = f"输出从 `{old}` 变为 `{new}`，" if old != new else ""
        changes.append(f'用例 {after["name"]}（输入 `{short(after["stdin"], 60)}`）{change}由失败变为通过。')
    if compact:
        return ""
    return f'与试跑 {base["number"]} 相比，试跑 {probe["number"]} 只改了本空。' + "".join(changes)


def describe_error(lines: list[str], row: dict, answer: str, reference: str, runs: list[dict], compiler: str) -> tuple[str, str, str]:
    first, last = row["source_line"], row["source_end_line"]
    before, after = neighbors(lines, first, last)
    current = lines[first - 1]
    supporting_run = row["supporting_run"]
    probe = runs[supporting_run] if supporting_run is not None else None
    single = row.get("attribution") == "single" and probe is not None and not row.get("counterfactual")
    check = ""
    if "requires pointer operand" in compiler and re.search(r'\bscanf\s*\(\s*"%d"\s*,', current):
        kind = "指针解引用与整数下标混淆"
        dereference = re.search(r"\*\s*(\w+)", answer)
        operand = f"`{dereference[0]}` 试图解引用 `{dereference[1]}`。" if dereference else ""
        effect = (
            f"scanf 的 %d 需要一个可写的 int * 地址。{operand}解引用运算符 * 用在非指针上时，"
            "读入语句编译失败，后续计算也无法执行。"
        )
        check = "先确认下标是整数，再检查传给 scanf 的参数是否为要写入的元素地址。"
    elif compiler and "expected ';'" in compiler and answer.strip() and not answer.strip().endswith(";"):
        kind = "语句末尾缺少分号"
        fixed = reference.strip() if reference.strip().endswith(";") else (answer.strip() + ";")
        effect = f"当前语句 `{short(answer)}` 缺少末尾分号 `;`，导致编译中断，后面的统计与输出都无法执行。"
        check = f"将 `{short(answer)}` 改为 `{short(fixed)}`（补上语句末尾的分号 `;`）。"
    elif compiler:
        kind = "编译诊断指向的局部表达式"
        effect = "这一语句未能通过编译，后面的处理与输出尚未执行。"
    elif row.get("counterfactual"):
        kind, effect = "逐空回退对照", recovery_text(row, runs)
    elif probe and (delta := loop_change(current, answer, reference)):
        counter, kind, effect = delta
        update = re.search(r"\b(\w+)\s*\+=\s*\*\(\s*\w+\s*\+\s*(\w+)\s*\)", lines[last]) if last < len(lines) else None
        if update and update[2] == counter:
            accumulator = update[1]
            effect += f" 这决定了下文是否把该下标的元素加到 `{accumulator}`。"
            printed = next((number for number in range(last + 1, min(len(lines), last + 8) + 1)
                            if OUTPUT.search(lines[number - 1]) and accumulator in SYMBOL.findall(lines[number - 1])), None)
            if printed:
                effect += f" `{accumulator}` 的差异会传到第 {printed} 行的输出。"
        else:
            effect += " 核对上下界差异如何改变下文的更新或比较。"
        check = "先列出应该访问的首末下标，再把最后一个合法下标代入循环条件。"
    elif row.get("line_evidence"):
        kind, effect = "单空输出行对照", row["line_evidence"]
    elif single:
        kind, effect = single_change(current, answer, reference) or ("单空对照定位", "")
    elif re.search(r"\b(?:for|while|range)\b", current):
        kind = "循环边界或条件待核对"
        effect = "这一条件控制下文循环体的执行次数。按输入列出首末下标，再核对输出差异能否由漏算或多算解释。"
    elif row["classification"] == "located":
        kind = "单空对照定位"
        effect = row["analysis"]
    else:
        kind = "局部数据流待核对"
        effect = "沿上文的赋值和下文的读取追踪当前值。现有证据不足以认定是哪一条语句造成问题。"

    if single:
        effect += recovery_text(row, runs)
    context = "\n".join(part for part in (f"上文 {before}。" if before else "",
        f"当前 {shown_line(lines, first)}。 {effect}", f"下文 {after}。" if after else "") if part)
    suggestion = row["hint"]
    if row.get("counterfactual"):
        suggestion = f"将 `{short(answer)}` 改为 `{short(reference)}`。参考组合通过，单独退回本空则失败。"
    elif probe and probe["status"] == "passed" and len(probe["compared"]) > 1:
        participants = "、".join(f"[{number}]" for number in probe["compared"])
        suggestion = f"将 {participants} 作为一组核对。本空可换为 {short(reference)}，一起替换后通过所给用例。"
    elif probe and row["status"] == "suspect":
        if probe["status"] == "passed":
            detail = "该对照在所给用例中通过。"
        elif single and probe["status"] in {"mismatch", "failed"}:
            names = "、".join(probe["cases"][i]["name"] for i in row["recovered_cases"])
            detail = f"单独替换本空后，用例 {names} 恢复通过，仍有其他用例未通过。"
        elif single:
            detail = "单空对照恢复了部分用例，其他用例尚未全部验证。"
        elif runs[0]["syntax"] and not probe["syntax"]:
            detail = "该对照已能运行，其他空位仍按后续输出核对。"
        else:
            detail = "该对照尚未通过全部验收，留意剩余诊断。"
        suggestion = f"{check}将 `{short(answer)}` 换成参考片段 `{short(reference)}`。{detail}"
    elif check and not probe:
        suggestion = check
    return context, kind, suggestion


def wrong_explanation(report: dict, source: str, answers: dict[int, str],
                      references: dict[int, str]) -> list[tuple[str, str]]:
    lines = source.split("\n")
    reviewed = [row for row in report["blanks"] if row["status"] != "matches"]
    located_blanks = [row for row in reviewed if row["classification"] == "located"]
    candidates = [row for row in reviewed if row["classification"] == "candidate"]
    unverified = [row for row in reviewed if row["classification"] == "unverified"]
    runs = report["runs"]
    bad = runs[0]["status"] in {"failed", "mismatch"}
    sites = runs[0]["diagnostics"]
    outside = list(dict.fromkeys(site["line"] for site in sites if not site["blanks"] and 1 <= site["line"] <= len(lines)))
    located = [f'[{row["id"]}]（第 {row["source_line"]} 行）' for row in located_blanks]
    located.extend(shown_line(lines, line) for line in outside)
    locations = ["已定位 " + "、".join(located)] if located else []
    if bad and candidates:
        locations.append("待核对候选\n" + "\n".join(f'[{row["id"]}]（第 {row["source_line"]} 行）{row["analysis"]}'
                                                       for row in candidates))
    if unverified:
        unverified_ids = "、".join(f'[{row["id"]}]（第 {row["source_line"]} 行）' for row in unverified)
        reason_hint = "（因前面编译未通过，暂未运行到这些空位）" if runs[0]["syntax"] else ""
        locations.append(f"未验证 {unverified_ids}{reason_hint}")
    matched = [f'[{row["id"]}]' for row in report["blanks"] if row["classification"] == "matches"]
    if matched:
        locations.append("本轮用例符合预期 " + "、".join(matched))
    if bad:
        checked = [f'[{row["id"]}]' for row in reviewed if row["comparison_runs"]]
        unchecked = [f'[{row["id"]}]' for row in reviewed if not row["comparison_runs"]]
        if checked:
            locations.append("已做对照 " + "、".join(checked))
        if unchecked:
            locations.append("未做对照 " + "、".join(unchecked))
    contexts, types, suggestions, experiences = [], [], [], {}
    for row in reviewed if bad else ():
        number = row["id"]
        if row["classification"] == "unverified":
            ref = references.get(number, "")
            if ref and answers[number].strip() != ref.strip():
                suggestions.append(f"[{number}]（第 {row['source_line']} 行）当前填写为 `{short(answers[number])}`，建议改为 `{short(ref)}`（修正编译错误后一并生效）。")
            continue
        compiler = next((site["message"] for site in sites if runs[0]["syntax"] and number in site["blanks"]), "")
        context, kind, suggestion = describe_error(lines, row, answers[number], references.get(number, ""), runs, compiler)
        contexts.append(f"[{number}]\n{context}")
        types.append(f'[{number}] {kind}。{row["analysis"]}')
        suggestions.append(f"[{number}] {suggestion}")
        for hit in row["experiences"]:
            experiences[hit["id"]] = hit
    for run in runs:
        if run["status"] == "passed" and len(run["compared"]) > 1:
            group = "、".join(f"[{n}]" for n in run["compared"])
            suggestions.append(f'联合修正结果（试跑 {run["number"]}）：同时替换 {group} 后，全部 {len(run["cases"])} 组用例通过。')
    for line in outside:
        before, after = neighbors(lines, line, line)
        contexts.insert(0, "\n".join(part for part in (f"上文 {before}。" if before else "",
                           f"诊断指向 {shown_line(lines, line)}。", f"下文 {after}。" if after else "") if part))
        types.insert(0, "报错位置位于模板语句。还需核对该行读到的值和语句边界。")
        suggestions.insert(0, "先检查报错行，再核对参与该语句的上游赋值。")
    types.extend(f'历史经验 {hit["id"]} · {hit["category"]}\n{hit["reminder"]}' for hit in experiences.values())
    locations.append(evidence_text(runs))
    return [
        ("一、错误定位与实测证据", "\n\n".join(locations)),
        ("二、上下端代码联系分析", "\n\n".join(contexts) or "当前证据没有定位到需要修改的代码。"),
        ("三、核心错误点定性", "\n\n".join(types) or "本轮没有足够证据判定具体错因。"),
        ("四、更正思路与修改建议", "\n\n".join(suggestions) or "可用更小的输入或独立预期继续核对。"),
    ]


def whole_outline(task: str, source: str) -> list[tuple[str, str]]:
    lines = source.split("\n")
    inputs = [i for i, line in enumerate(lines, 1) if INPUT.search(line)]
    outputs = [i for i, line in enumerate(lines, 1) if OUTPUT.search(line)]
    loops = [i for i, line in enumerate(lines, 1) if re.search(r"\b(?:for|while)\b", line)]
    pointer = next((i for i, line in enumerate(lines, 1) if re.search(r"\bint\s*\*\s*\w+\s*=", line)), None)
    flow = []
    if pointer:
        flow.append(f"准备数据位置\n{shown_line(lines, pointer)} 中的指针保存初始地址，后续通过这个地址访问数据。")
    if inputs:
        detail = "scanf 的目标参数写入数据到指定地址。" if "scanf" in lines[inputs[0] - 1] else "核对输入的值和类型转换。"
        flow.append(f"读取输入\n{shown_line(lines, inputs[0])}。{detail}")
    if loops:
        positions = "，".join(shown_line(lines, number) for number in loops[:3])
        update = next((i for i, line in enumerate(lines, 1) if re.search(r"\w\s*(?:\+=|-=|\*=)", line)), None)
        detail = f"循环处理的值在 {shown_line(lines, update)} 更新。" if update else "再看循环体如何更新数据。"
        flow.append(f"循环处理\n{positions}。条件控制访问范围，步长决定索引如何推进。{detail}")
    if outputs:
        flow.append(f"生成输出\n{shown_line(lines, outputs[0])} 输出计算结果，按题意核对数据、顺序和分隔符。")
    blocks = [f"块 {index}｜{part}" for index, part in enumerate(flow, 1)]
    return [
        ("题意与整体思路", task.strip() or "模板中的声明、赋值和控制流确定了各空之间的联系。"),
        ("代码流程", "\n\n".join(blocks) or "沿源码核对变量初始化、关键计算和结果输出。"),
    ]
