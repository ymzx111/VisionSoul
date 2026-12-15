"""Read-only aggregation of confirmed slot corrections. Never infer a skill from one question."""
import re
import sqlite3
from contextlib import closing

from app.services.mistake_memory import _library_connection, _question_keys, confirmed_cards

LABELS = {
    "direction": "递增与递减方向",
    "remainder": "取余判断",
    "comparison": "比较条件",
    "update": "累加与累减",
    "dereference": "指针解引用",
    "address": "取地址",
    "index": "数组下标",
    "semicolon": "语句末尾分号",
    "other": "待归类",
}


def category(answer, replacement, language):
    # Classify the observed edit, not a guessed cause (e.g. a changed index need not overflow).
    if re.search(r"""['"]|//|/\*|#""", answer + replacement):
        return "other"
    old, new = (re.sub(r"\s+", "", s) for s in (answer, replacement))
    if language == "c" and (old + ";" == new or new + ";" == old):
        return "semicolon"
    old, new = (s.removesuffix(";") for s in (old, new))
    if old == new:
        return "other"
    if language == "c":
        for op, label in (("*", "dereference"), ("&", "address")):
            if any(re.fullmatch(r"[A-Za-z_]\w*", a) and b == op + a
                   for a, b in ((old, new), (new, old))):
                return label
        if re.fullmatch(r"(?:\w+)?(?:\+\+|--)|(?:\+\+|--)\w+", old) and (
                old.replace("++", "--") == new or old.replace("--", "++") == new):
            return "direction"
    if re.fullmatch(r"[A-Za-z_]\w*[+-]=\w+", old) and (
            old.replace("+=", "-=") == new or old.replace("-=", "+=") == new):
        return "direction" if old.endswith("=1") else "update"
    if re.fullmatch(r"\w+\[[\w+-]+\]", old) and re.fullmatch(r"\w+\[[\w+-]+\]", new):
        if old.partition("[")[0] == new.partition("[")[0]:
            return "index"
    pattern = r"([^<>=!&|]*)(==|!=|<=|>=|<|>)([^<>=!&|]*)"
    a, b = (re.fullmatch(pattern, s) for s in (old, new))
    if a and b:
        if "%" in a[1] and a[1] == b[1] and re.fullmatch(r"-?\d+\)*", a[3]) and re.fullmatch(r"-?\d+\)*", b[3]):
            return "remainder"
        if (a[1], a[3]) == (b[1], b[3]):
            return "comparison"
    return "other"


def mistake_stats(settings):
    result = dict(profile=settings.mistake_profile, questions=0, attempts=0, occurrences=0, items=[])
    if not settings.mistake_database_path.is_file():
        return result
    groups, questions, attempts = {}, set(), set()
    with closing(_library_connection(settings)) as db:
        aliases = _question_keys(db)
        rows = db.execute("""
            SELECT a.question, a.submission_id, a.recorded_at, m.slot,
                   coalesce(json_extract(a.snapshot, '$.task.计算与统计口径'),
                            CASE WHEN json_type(a.snapshot, '$.task') = 'text'
                                 THEN json_extract(a.snapshot, '$.task') END, '') AS title,
                   json_extract(a.snapshot, '$.evidence.submission.language') AS language,
                   m.answer, m.replacement
            FROM attempts a JOIN mistakes m ON m.attempt = a.id
            ORDER BY a.recorded_at DESC, a.rowid DESC, m.slot
        """)
        for row in rows:
            key = category(row["answer"], row["replacement"], row["language"])
            question = aliases.get(row["question"], row["question"])
            attempt = row["submission_id"]
            questions.add(question)
            attempts.add(attempt)
            result["occurrences"] += 1
            if key not in groups:
                groups[key] = dict(category=key, label=LABELS[key], occurrences=0,
                                   last_seen=row["recorded_at"], examples={}, submissions=set(), recent=[])
            group = groups[key]
            group["occurrences"] += 1
            group["submissions"].add(attempt)
            # Rows are ordered by submission then slot. Cap links, not totals.
            recent = group["recent"]
            if recent and recent[-1]["submission_id"] == attempt:
                recent[-1]["slots"].append(row["slot"])
            elif len(recent) < 3:
                recent.append(dict(submission_id=attempt, created_at=row["recorded_at"],
                                   title=row["title"], slots=[row["slot"]]))
            # Keep one link per question so repeated attempts cannot crowd out other examples.
            if question not in group["examples"]:
                group["examples"][question] = dict(question=question, submission_id=attempt, slot=row["slot"])
    result.update(questions=len(questions), attempts=len(attempts))
    for key, group in groups.items():
        examples = group["examples"]
        group.update(questions=len(examples), attempts=len(group.pop("submissions")),
                     cross_question=key != "other" and len(examples) >= 2,
                     examples=list(examples.values())[:3])
        result["items"].append(group)
    result["items"].sort(key=lambda g: (g["category"] == "other", -g["questions"], -g["occurrences"]))
    return result


FOCUS = {
    "direction": "用一次更新前后的变化，说明变量该往哪个方向走",
    "remainder": "对照一个满足条件和一个不满足条件的值，说明余数",
    "comparison": "把相等的边界值代入两种条件，说明走哪个分支",
    "update": "跟踪一轮更新，说明累积值应增加还是减少",
    "dereference": "区分正在使用的地址和该地址中的值",
    "address": "说明接收方需要地址还是值",
    "index": "跟踪当前下标和它对应的具体元素",
    "semicolon": "说明语句在哪里结束以及下一条语句的作用",
}


def _repeated(settings):
    try:
        return {g["category"]: g for g in mistake_stats(settings)["items"] if g["cross_question"]}
    except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError):
        return {}


def history_prompt(settings):
    hints = [LABELS[k] + "：" + FOCUS[k] for k in _repeated(settings) if k in FOCUS]
    if not hints:
        return ""
    return ("\n仅用于最后撰写 contexts。先独立完成转写、求解和自测，不据此猜测原答或判错。"
            "以下是学习者跨题反复遇到的难点，仅当本空实际修改与之相符时，在原有两句话中针对性说明。"
            "不要提及历史、次数或其他题目。\n" + "；".join(hints))


def apply_history(settings, view):
    """Attach prior counts before collection, never to provisional or unconfirmed corrections."""
    if view.get("provisional_ids") or not view["cards"]:
        return
    history = _repeated(settings)
    if not history:
        return
    language = view["evidence"]["submission"]["language"]
    for card in confirmed_cards(view):
        key = category(card["answer"], card["replacement"], language)
        if key not in history:
            continue
        group = history[key]
        # A template and a photo of it can have distinct question IDs.
        tip = f"本次之前，已收录 {group['occurrences']} 处「{LABELS[key]}」错误。"
        if not card.get("ai_context"):
            tip += FOCUS[key] + "。"
        card["reminder"] = tip + (card.get("reminder") or "")
