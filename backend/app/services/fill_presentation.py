"""A compact review backed by the existing, unmodified diagnostic record."""
import re

from app.services.fill_review import evidence_text


class ReviewSections(list):
    """Keep legacy reports readable while carrying their current presentation."""

    def __init__(self, sections, view):
        super().__init__(sections)
        self.view = view


def labels(numbers):
    return "".join(f"[{number}]" for number in numbers)


def compact_review(report, source, references, *, corrected=None):
    runs = [*report["runs"], *([corrected] if corrected else [])]
    passed = [row["id"] for row in report["blanks"] if row["classification"] == "matches"]
    cards = []
    lines = source.splitlines()
    for row in report["blanks"]:
        if row["classification"] == "matches":
            continue
        answer = row["answer"]
        reference = references.get(row["id"])
        line = lines[row["source_line"] - 1]
        sites = [site for site in runs[0]["diagnostics"] if row["id"] in site["blanks"]]
        declaration = re.search(r"\b(?:int|long|float|double)\s+(\w+)\s*=", line)
        if row["classification"] == "unverified":
            reason = row["hint"] if row["status"] in {"awaiting_input", "unavailable", "busy", "ran", "limit", "awaiting_file", "file_unused"} else "现有试跑未能单独验证这一空，请结合已确认的题意复验。"
        elif sites and runs[0]["syntax"]:
            if declaration and re.search(r"[+*/><=-]\s*$", answer):
                reason = f"这里要为 {declaration[1]} 设置初值；原答末尾的运算符缺少右侧数值，初始化语句无法编译。"
            elif re.search(r"\b(?:for|while)\b", line):
                reason = "这里需要完整的循环判断；原答的运算符组合不合法，程序无法判断何时继续遍历。"
            elif "*" in answer and "p" in answer:
                reason = "这里要按下标读取 p 指向的数组元素；原答的地址偏移表达式不完整，无法编译并取出元素值。"
            elif re.search(r"[+*/><=-]\s*$", answer):
                reason = "本行表达式缺少运算符右侧的值，语句无法编译，后续计算尚未执行。"
            else:
                reason = "填写的表达式使所在语句无法编译，后面的计算和输出尚未执行。"
        elif row["supporting_run"] is None:
            reason = "已经做过对照试跑，但没有足够证据把错误归到这一空。请保留待核对状态。"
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
        support = row.get("supporting_run")
        if row["status"] == "coupled":
            reason += " 这些空分别替换仍失败，一起更正后通过；本轮确认组合有效，逐空作用及组合是否最小仍待核对。"
        elif row.get("attribution") == "single":
            names = "、".join(runs[support]["cases"][index]["name"] for index in row["recovered_cases"])
            reason += f" 只改本空后，{names} 从失败变为通过；其他原已通过的用例保持通过。"
        elif row.get("recovered_cases") and row.get("attribution") != "single":
            reason += " 单独替换本空可使失败用例通过，但其他被测空位也能修复相同用例，当前无法唯一归因。"
        elif support is not None and runs[support]["status"] == "passed":
            reason += " 对照修改后，本轮用例通过。"
        elif support is not None and runs[0]["syntax"] and not runs[support]["syntax"]:
            reason += " 改这一空后已能运行，仍需检查其他空位。"
        pointer_or_loop = bool(re.search(r"\b(?:for|while|range|scanf)\b|\*", line))
        reminders = list(dict.fromkeys(re.sub(r"\bEXP-[A-Z0-9-]+\b", "", hit["reminder"]).strip()
                                      for hit in row["experiences"]
                                      if hit["category"] != "指针与循环边界" or pointer_or_loop))
        cards.append({"id": row["id"], "line": row["source_line"], "answer": answer,
                      "classification": row["classification"], "reason": reason,
                      "attribution": row.get("attribution", row["classification"]),
                      "verdict": ("已定位单空" if row.get("attribution") == "single" else "组合候选" if row["status"] == "coupled"
                                  else {"located": "需修改", "candidate": "待核对候选", "unverified": "未验证"}[row["classification"]]),
                      "compared": bool(row["comparison_runs"]),
                      "replacement": reference, "reminder": reminders[0].split("。")[0] + "。" if reminders else None})
    parts = [f'共 {len(report["blanks"])} 空']
    if passed:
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
    if corrected is not None:
        parts.append("修正版用例通过" if corrected["status"] == "passed" else "修正版尚未通过全部对照")
    elif any(run["status"] == "passed" for run in runs):
        parts.append("对照修正后用例通过")
    details = evidence_text(runs) + "\n\n原作答完整代码\n" + source
    diagnostics = "\n\n".join(run["diagnostic"] for run in runs if run["diagnostic"])
    if diagnostics:
        details += "\n\n编译与运行诊断\n" + diagnostics
    summary = "；".join(parts) + "。"
    if report["blanks"]:
        recognized = "；".join(
            f"[{row['id']}] {row['answer'].strip() or '（空）'}"
            for row in report["blanks"]
        )
        summary += f"\n本轮识别到的原答：{recognized}（若与图片原答不符，请直接文字指出对应空号）。"
    return {"summary": summary, "passed": passed, "cards": cards,
            "details": details, "evidence": {**report, "runs": runs, "source": source}}
