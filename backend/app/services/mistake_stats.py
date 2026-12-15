"""Read-only aggregation of confirmed slot corrections. Never infer a skill from one question."""
import re
from contextlib import closing

from app.services.mistake_memory import _library_connection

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
        rows = db.execute("""
            SELECT a.question, a.submission_id, a.recorded_at, m.slot,
                   json_extract(a.snapshot, '$.evidence.submission.language') AS language,
                   m.answer, m.replacement
            FROM attempts a JOIN mistakes m ON m.attempt = a.id
            ORDER BY a.recorded_at DESC, a.rowid DESC, m.slot
        """)
        for row in rows:
            key = category(row["answer"], row["replacement"], row["language"])
            question, attempt = row["question"], row["submission_id"]
            questions.add(question)
            attempts.add(attempt)
            result["occurrences"] += 1
            if key not in groups:
                groups[key] = dict(category=key, label=LABELS[key], occurrences=0,
                                   last_seen=row["recorded_at"], examples={}, submissions=set())
            group = groups[key]
            group["occurrences"] += 1
            group["submissions"].add(attempt)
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
