"""A compact review backed by the existing, unmodified diagnostic record."""
import re

from app.services.fill_review import evidence_text, recovery_text, single_change


class ReviewSections(list):
    """Keep legacy reports readable while carrying their current presentation."""

    def __init__(self, sections, view):
        super().__init__(sections)
        self.view = view


def labels(numbers):
    return "".join(f"[{number}]" for number in numbers)


_DIFF_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|==|!=|<=|>=|\+\+|--|&&|\|\||<<|>>|\+=|-=|\S')


def _strip_trailing_c_comment(text: str) -> str:
    """安全剥离参考片段尾部的行内 // 说明注释，不误伤字符串字面量内的 //。"""
    in_quote = ""
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote:
            escaped = True
            continue
        if in_quote:
            if ch == in_quote:
                in_quote = ""
            continue
        if ch in ('"', "'"):
            in_quote = ch
        elif ch == "/" and idx + 1 < len(text) and text[idx + 1] == "/":
            return text[:idx].rstrip()
    return text


def _minimal_change(answer: str, reference: str) -> str:
    """提取原答与参考片段之间发生变化的最小代码差异（如 upper → lower），无公共前后缀时保持完整对照。"""
    old_text = answer.strip()
    new_text = reference.strip()
    if "//" not in old_text and "//" in new_text:
        new_text = _strip_trailing_c_comment(new_text)
    # 若参考片段包含多行但首行与原答结构相近（如模型顺带补了后续输出行），仅对比对应行。
    if "\n" not in old_text and "\n" in new_text:
        first_line = new_text.splitlines()[0].strip()
        if first_line and _DIFF_TOKEN.findall(first_line)[:2] == _DIFF_TOKEN.findall(old_text)[:2]:
            new_text = first_line
    old_tokens = _DIFF_TOKEN.findall(old_text)
    new_tokens = _DIFF_TOKEN.findall(new_text)
    if not old_tokens or not new_tokens or old_tokens == new_tokens:
        return f"{old_text} → {new_text}"
    prefix = 0
    while prefix < len(old_tokens) and prefix < len(new_tokens) and old_tokens[prefix] == new_tokens[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < len(old_tokens) - prefix and suffix < len(new_tokens) - prefix
           and old_tokens[-1 - suffix] == new_tokens[-1 - suffix]):
        suffix += 1
    old_mid = old_tokens[prefix:len(old_tokens) - suffix]
    new_mid = new_tokens[prefix:len(new_tokens) - suffix]
    if old_mid and new_mid and (prefix > 0 or suffix > 0):
        return f'{" ".join(old_mid)} → {" ".join(new_mid)}'
    return f"{old_text} → {new_text}"


def compact_review(report, source, references, *, corrected=None, provisional_ids=()):
    runs = [*report["runs"], *([corrected] if corrected else [])]
    passed = [row["id"] for row in report["blanks"] if row["classification"] == "matches"]
    cards = []
    lines = source.splitlines()
    for row in report["blanks"]:
        if row["classification"] == "matches":
            continue
        answer = row["answer"]
        reference = references.get(row["id"])
        # 原答与参考片段完全一致的未验证空位（如因其他空编译报错导致未运行到），不展示为无意义的错题卡片。
        if row["classification"] == "unverified" and reference is not None and answer.strip() == reference.strip():
            continue
        line = lines[row["source_line"] - 1]
        sites = [site for site in runs[0]["diagnostics"] if row["id"] in site["blanks"]]
        declaration = re.search(r"\b(?:int|long|float|double)\s+(\w+)\s*=", line)
        if row["classification"] == "unverified":
            reason = row["hint"] if row["status"] in {"awaiting_input", "unavailable", "busy", "ran", "limit", "awaiting_file", "file_unused"} else "现有试跑未能单独验证这一空，请结合已确认的题意复验。"
            if row["status"] == "limit":
                detail = runs[0].get("detail", "")
                if "输出超过" in detail:
                    reason = detail + "请检查打印语句的位置和重复次数，暂不能据此判定本空。"
                elif "隔离器" in detail:
                    reason = detail + "缺少具体异常信息，尚不能确定出错位置。"
                elif re.search(r"(?m)^\s*while\b", source):
                    reason = (detail or reason) + "请检查每轮是否更新了循环条件中的变量，超限本身不能证明是死循环。"
        elif sites and runs[0]["syntax"]:
            site_msgs = " ".join(site.get("message", "") for site in sites)
            if "expected ';'" in site_msgs and not answer.strip().endswith(";"):
                if re.search(r"\b(\w+)\s*(?:\+\+|--)", answer):
                    var = re.search(r"\b(\w+)\s*(?:\+\+|--)", answer)[1]
                    reason = f"C 语言每条语句结尾需要加分号 ;。这里的 {answer.strip()} 用来在循环中更新 {var}，漏掉分号会导致编译报错，补上 ; 后循环才能正常推进。"
                else:
                    reason = f"C 语言每条语句结尾需要加分号 ;。这里的 {answer.strip()} 漏掉了结束分号，补上 ; 后语句才能正常编译执行。"
            elif declaration and re.search(r"[+*/><=-]\s*$", answer):
                reason = f"这里要为 {declaration[1]} 设置初值；原答末尾的运算符缺少右侧数值，补齐数值后初始化才能生效。"
            elif re.search(r"\b(?:for|while)\b", line):
                reason = "这里需要完整的循环判断条件；原答的运算符组合不合法，修正条件后循环才能正常判断边界。"
            elif "*" in answer and "p" in answer:
                reason = "这里要按下标读取 p 指向的数组元素；原答的地址偏移表达式不完整，补全后才能取出元素值。"
            elif re.search(r"(?<!\+)\+(?!\+)|(?<!-)-(?!-)|[*/><=]\s*$", answer.rstrip()):
                reason = "原答表达式缺少运算符右侧的值，补齐完整表达式后才能通过编译。"
            else:
                reason = "原答存在语法错误导致无法编译，按下方建议修正后即可正常执行。"
        elif row.get("attribution") == "isolated":
            reason = row["analysis"]
        elif row["supporting_run"] is None:
            reason = "已经做过对照试跑，但没有足够证据把错误归到这一空。请保留待核对状态。"
        elif row.get("attribution") == "single" and (change := single_change(line, answer, reference or "")):
            reason = change[1]
        elif declaration and reference == "0" and re.fullmatch(r"-?\d+", answer.strip()):
            reason = f'{declaration[1]} 用来累计结果，应从 0 开始；原答从 {answer.strip()} 开始，会把初始偏差带到最终输出。'
        elif reference and re.sub(r"\s", "", answer).replace("<=", "<").replace(">=", ">") == re.sub(r"\s", "", reference) and ("<=" in answer or ">=" in answer):
            reason = "这里应严格比较大小；原答包含相等的情况，会把边界值也算入统计。"
        elif re.search(r"\b(?:for|while|range)\b", line):
            reason = "这里的条件决定循环体处理哪些元素；原条件使处理范围偏离题意，影响后续统计结果。"
        elif re.search(r"\b(?:printf|print)\s*\(", line):
            reason = "这里应输出前面算出的结果；当前片段使输出与预期不符。"
        else:
            reason = "这一空参与后续计算；对照替换改变了本轮结果，请结合下方修改核对取值。"
        if row.get("attribution") == "single" and row.get("recovered_cases"):
            runtime = recovery_text(row, runs, compact=True, runtime_only=True)
            reason = runtime or reason + recovery_text(row, runs, compact=True)
        if row.get("line_evidence"):
            reason = "只改这一空后，" + row["line_evidence"]
        elif row["status"] == "coupled":
            reason = "各空单独替换均未通过，一起替换后通过。还不能确定每一空都需要改。"
        elif row.get("recovered_cases") and row.get("attribution") != "single":
            reason = "其他空也能单独修复相同用例，当前无法唯一归因。"
        pointer_or_loop = bool(re.search(r"\b(?:for|while|range|scanf)\b|\*", line))
        reminders = list(dict.fromkeys(re.sub(r"\bEXP-[A-Z0-9-]+\b", "", hit["reminder"]).strip()
                                      for hit in row["experiences"]
                                      if hit["category"] != "指针与循环边界" or pointer_or_loop))
        display_answer = line.strip() if (line.strip() and answer.strip() in line and len(line.strip()) <= 120) else answer
        display_change = _minimal_change(answer, reference) if reference is not None else None
        cards.append({"id": row["id"], "line": row["source_line"], "answer": answer,
                      "display_answer": display_answer, "display_change": display_change,
                      "classification": row["classification"], "reason": reason,
                      "attribution": row.get("attribution", row["classification"]),
                      "verdict": ("逻辑错" if row.get("attribution") == "single" else "组合候选" if row["status"] == "coupled"
                                  else {"located": "需修改", "candidate": "待核对候选", "unverified": "未验证"}[row["classification"]]),
                      "compared": bool(row["comparison_runs"]),
                      "replacement": reference, "reminder": reminders[0].split("。")[0] + "。" if reminders else None})
    parts = [f'已确认 {len(report["blanks"])} 空' if provisional_ids else f'共 {len(report["blanks"])} 空']
    differing = []
    if runs and all(run["status"] == "passed" for run in runs):
        differing = [row["id"] for row in report["blanks"]
                     if row["id"] in references and row["answer"] != references[row["id"]]]
    if differing:
        parts.append("原答通过本轮用例")
    elif passed:
        parts.append(f"第 {labels(passed)} 空在本轮用例中通过")
    wrong = [card["id"] for card in cards if card["classification"] == "located"]
    combinations = [card["id"] for card in cards if card["attribution"] == "combination"]
    candidates = [card["id"] for card in cards if card["classification"] == "candidate" and card["compared"] and card["attribution"] != "combination"]
    suspects = [card["id"] for card in cards if card["classification"] == "candidate" and not card["compared"]]
    unchecked = [card["id"] for card in cards if card["classification"] == "unverified"]
    if wrong:
        parts.append(f"第 {labels(wrong)} 空已实测判错，需修改")
    if candidates:
        parts.append(f"第 {labels(candidates)} 空已对照，待核对")
    if combinations:
        parts.append(f"第 {labels(combinations)} 空为组合候选，组合试跑通过")
    if suspects:
        parts.append(f"第 {labels(suspects)} 空为诊断候选，未做对照")
    if unchecked:
        parts.append(f"第 {labels(unchecked)} 空待验证")
    retained = [row["id"] for row in report["blanks"] if row["classification"] == "unverified"
                and row["id"] in references and row["answer"].strip() == references[row["id"]].strip()]
    if retained:
        parts.append(f"第 {labels(retained)} 空与参考一致，未单独验证")
    if report.get("status") == "limit" and not cards:
        parts.append("原答与参考版均触发运行资源上限（可能存在死循环或递归缺少终止条件），请重点核对循环推进与递归终止边界")
    if corrected is not None:
        conflicts = report.get("expectation_conflicts") or []
        sample_conflicts = report.get("sample_conflicts") or []
        if corrected["status"] == "passed":
            parts.append("修正版用例通过")
        elif conflicts:
            parts.append("自测预期待核对（修正版输出与未核实的模型预期不符）")
        else:
            parts.append("修正版尚未通过全部对照")
        if sample_conflicts:
            parts.append("题面样例与本地核算存在差异，已保留原样例供复核")
        if corrected["status"] == "mismatch" and not conflicts and any(
            old.get("status") == new.get("status") == "mismatch"
            and old.get("stdin") == new.get("stdin") and old.get("expected") == new.get("expected")
            and old.get("actual") == new.get("actual") and not (old.get("actual") or "").endswith("…")
            for old, new in zip(runs[0]["cases"], corrected["cases"])
        ):
            parts.append("原答和修正版有相同输出且都与预期不符，请核对样例预期和两版共用的代码")
    elif any(run["status"] == "passed" for run in runs[1:]):
        parts.append("对照修正后用例通过")
    source_title = "暂用参考补齐后的试跑代码" if provisional_ids else "原作答完整代码"
    details = evidence_text(runs) + f"\n\n{source_title}\n" + source
    diagnostics = "\n\n".join(run["diagnostic"] for run in runs if run["diagnostic"])
    if diagnostics:
        details += "\n\n编译与运行诊断\n" + diagnostics
    summary = "；".join(parts) + "。"
    if differing:
        summary += (f"\n第 {labels(differing)} 空原答与参考答案不同，但本轮用例未能区分输出差异"
                    "（可能用例过于对称），建议补充区分性用例复验。")
    if report["blanks"]:
        recognized = "；".join(
            f"[{row['id']}] {row['answer'].strip() or '（空）'}"
            for row in report["blanks"]
        )
        summary += f"\n本轮识别到的原答：{recognized}（若与原始作答不符，请直接文字指出对应空号）。"
    return {"summary": summary, "passed": passed, "cards": cards, "provisional_ids": list(provisional_ids),
            "details": details, "evidence": {**report, "runs": runs, "source": source}}
