"""Local, append-only evidence for confirmed mistakes. Never scan historical chats."""
import hashlib
import json
import logging
import re
import sqlite3
import tokenize
from contextlib import closing
from datetime import datetime, timezone

from app.services.fill_analysis import filled_source, template_blanks
from app.services.source_files import parse_generated_code_or_infer, parse_task_checklist

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY, submission_id TEXT UNIQUE NOT NULL, recorded_at TEXT NOT NULL,
    question TEXT NOT NULL, snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mistakes (
    attempt TEXT REFERENCES attempts(id), slot INTEGER NOT NULL, answer TEXT NOT NULL,
    replacement TEXT NOT NULL, PRIMARY KEY(attempt, slot)
);
CREATE VIEW IF NOT EXISTS mistake_counts AS
    SELECT question, slot, answer, replacement, count(*) AS occurrences, max(recorded_at) AS last_seen
    FROM mistakes JOIN attempts ON attempts.id = mistakes.attempt
    GROUP BY question, slot, answer, replacement;
"""


def _fingerprint(identity):
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def previous_video_reading(settings, video_id):
    """Local cross-check only. Never backfill a missing answer or reuse a verdict."""
    try:
        path = settings.mistake_database_path
        if not path.is_file():
            return {}
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            row = db.execute("SELECT snapshot FROM attempts WHERE question=? ORDER BY rowid DESC LIMIT 1",
                             (_fingerprint(["c", "video", video_id]),)).fetchone()
        if row:
            data = json.loads(row[0])
            if not data.get("provisional_ids"):
                return {b["id"]: b["answer"] for b in data["evidence"]["blanks"]}
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        logger.warning("跳过本次历史录屏核对")
    return {}


def confirmed_cards(view):
    evidence = view["evidence"]
    rows = {r["id"]: r for r in evidence["blanks"]}
    runs = evidence["runs"]
    normalize = str.rstrip if evidence.get("submission", {}).get("language") == "python" else str.strip
    for card in view["cards"]:
        slot = card["id"]
        row = rows.get(slot)
        if (not row or slot in view.get("provisional_ids", []) or card["classification"] != "located"
                or row["classification"] != "located" or row.get("attribution") == "combination"
                or not card.get("replacement") or card["answer"] != row["answer"]
                or normalize(card["answer"]) == normalize(card["replacement"])):
            continue
        probe = row.get("supporting_run")
        if (isinstance(probe, int) and 0 < probe < len(runs)
                and probe in row["comparison_runs"] and slot in runs[probe]["compared"]):
            yield card


def _independent_slots(evidence):
    """Keep only proven single-slot fixes when the corrected run has disputed expectations."""
    runs = evidence["runs"]
    final = runs[-1]
    cases = final.get("cases", [])
    disputed = {item["index"] for item in evidence["expectation_conflicts"]}
    if (final["status"] != "mismatch" or evidence.get("sample_conflicts")
            or disputed != {i for i, c in enumerate(cases) if c["status"] == "mismatch"}
            or any(c["status"] not in {"passed", "mismatch"} for c in cases)):
        return set()
    trusted = {i for i, c in enumerate(cases) if i not in disputed and c.get("expected") is not None
               and c.get("expected_source") in {"user", "problem_sample", "local_verified"}}
    slots = set()
    for row in evidence["blanks"]:
        idx = row.get("supporting_run")
        if not isinstance(idx, int) or not 0 < idx < len(runs) - 1:
            continue
        probe = runs[idx]
        if probe.get("compared") != [row["id"]] or probe.get("syntax"):
            continue
        if probe.get("label") == "单空编译对照" and runs[0].get("syntax"):
            slots.add(row["id"])
        elif trusted.intersection(row.get("recovered_cases", [])):
            slots.add(row["id"])
    return slots


def collect_mistakes(settings, view, template, *, request_id=None, reply="", task_note="", video_id=None):
    """Only called on fresh local verification. Storage failure must not break delivery."""
    try:
        evidence = view["evidence"]
        runs = evidence["runs"]
        if not runs or runs[0]["status"] not in {"mismatch", "failed", "limit"}:
            return
        passed = next((r for r in reversed(runs) if r["status"] == "passed" and r["cases"]
                       and any(c.get("expected") is not None for c in r["cases"])), None)
        cards = list(confirmed_cards(view))
        mixed = bool(evidence.get("expectation_conflicts"))
        if mixed:
            if not request_id:
                return
            independent = _independent_slots(evidence)
            cards = [card for card in cards if card["id"] in independent]
        if not cards or (not mixed and not passed):
            return

        from app.services.python_result_window import card_context, card_result

        submission = evidence["submission"]
        language = submission["language"]
        if video_id and language == "python":
            # Partial video transcripts can shift slot identities. Never persist
            # a diagnosis caused by an incomplete or duplicated template boundary.
            if view.get("provisional_ids") or any(
                re.match(r"^\s*(?:[+\-*/%]|//)=", line)
                or re.match(r"^\s*(?:if|elif|while|for|else)\b.*::\s*(?:#.*)?$", line)
                for line in evidence["source"].splitlines()
            ):
                return
        template = template.replace("\r\n", "\n").replace("\r", "\n")
        task = parse_task_checklist(reply) if reply else task_note
        if request_id:
            if not mixed and passed is not runs[-1]:
                return
            _, corrected = parse_generated_code_or_infer(reply)
        else:
            values = {row["id"]: row["answer"] for row in evidence["blanks"]}
            replacements = {c["id"]: c["replacement"] for c in view["cards"]}
            values.update({n: replacements[n] for n in passed["changed"]})
            corrected = filled_source(template, template_blanks(template, language), values)[0]

        lines = evidence["source"].splitlines()
        snapshot = dict(template=template, task=task, corrected=corrected, evidence=evidence,
                        summary=view["summary"], details=view["details"],
                        provisional_ids=view.get("provisional_ids", []),
                        cards=[dict(c, context=c.get("ai_context") or card_context(c, lines),
                                    result=card_result(c, runs, lines)) for c in cards])
        identity = [language, template, task]
        entries = [(c["id"], c["answer"], c["replacement"]) for c in cards]
        if video_id and language == "c":
            from app.services.photo_fill import invalid_video_fragment, source_tokens

            if (view.get("provisional_ids") or invalid_video_fragment(evidence["source"]) or
                    any(invalid_video_fragment(b["answer"]) for b in evidence["blanks"])):
                return
            # OCR can vary whitespace, statement boundaries and the wording of the task.
            # Preserve the exact text in the snapshot; group by recording and C tokens.
            def fragment(value):
                tokens = source_tokens(value, "c")
                if tokens[-1:] == [";"]:
                    tokens.pop()
                if tokens[:2] == ["if", "("] and tokens[-1:] == [")"]:
                    tokens = tokens[2:-1]
                return " ".join(tokens)

            # A non-lvalue assignment in place of a comparison can be a lost
            # equality sign. A compile error alone cannot confirm that reading.
            if runs[0].get("syntax"):
                entries = [(n, old, new) for n, old, new in entries
                           if not ("=" in source_tokens(old, "c") and "==" in source_tokens(new, "c"))]
                if not entries:
                    return
                snapshot["cards"] = [c for c in snapshot["cards"] if c["id"] in {n for n, _, _ in entries}]
            identity = [language, "video", video_id]
            entries = [(slot, fragment(old), fragment(new)) if fragment(old) != fragment(new)
                       else (slot, old, new) for slot, old, new in entries]
        fingerprint = _fingerprint(identity)
        key = f"chat:{request_id}" if request_id else "local:" + submission["id"]
        path = settings.mistake_database_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            added = db.execute("INSERT INTO attempts VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING",
                               (key, submission["id"], datetime.now(timezone.utc).isoformat(),
                                fingerprint, json.dumps(snapshot, ensure_ascii=False)))
            if added.rowcount:
                db.executemany("INSERT INTO mistakes VALUES (?,?,?,?)",
                               [(key, *entry) for entry in entries])
    except Exception as error:
        logger.warning("本次错题未写入本地库 (%s)", type(error).__name__)


def _library_connection(settings):
    path = settings.mistake_database_path.resolve()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    db.row_factory = sqlite3.Row
    return db


def _exercise_key(language, template, rows, cards):
    """Compare the marked exercise with verified fills, not the model's rewritten solution."""
    from app.services.photo_fill import source_tokens

    blanks = template_blanks(template, language)
    values = {b["id"]: b["answer"] for b in rows if b.get("classification") == "matches"}
    values.update({c["id"]: c["replacement"] for c in cards})
    # Keep slot positions even when one transcription puts the semicolon outside the blank.
    marked = {b.id: f"VS_SLOT_{b.id} " + values[b.id].strip() for b in blanks}
    source = filled_source(template, blanks, marked)[0]
    tokens = source_tokens(source, language)
    if len(tokens) < 12 or "VS_SLOT_" in template:
        return None  # Very short generic skeletons cannot disambiguate different tasks.
    return _fingerprint([language, tokens])


def _c_line_key(template, rows, cards):
    """Secondary match for C recordings that expanded fragments to full lines."""
    from app.services.photo_fill import source_tokens

    blanks = template_blanks(template, "c")
    original = {b["id"]: b["answer"] for b in rows}
    fixed = original | {c["id"]: c["replacement"] for c in cards}
    anchors = []
    whole = True
    for b in blanks:
        start = template.rfind("\n", 0, b.start) + 1
        tail = template[b.end:].split("\n", 1)[0]
        if "\n" in original[b.id].strip() or "\n" in fixed[b.id].strip():
            return None
        whole &= not (template[start:b.start].strip() or tail.strip())
        anchors.append((b.id, start))
    if len({start for _, start in anchors}) != len(blanks):
        return None
    pair = []
    for answers in (original, fixed):
        code, spans = filled_source(template, blanks, answers)
        positions = [(slot, len(source_tokens(code[:code.rfind("\n", 0, spans[slot][0]) + 1], "c")))
                     for slot, _ in anchors]
        pair.append((source_tokens(code, "c"), positions))
    return _fingerprint(pair), whole


def _question_keys(db):
    """Read-only aliases. Preserve existing recording groups and all submission IDs."""
    aliases, first, lines = {}, {}, {}
    for row in db.execute("""
        SELECT question, json_extract(snapshot, '$.template') AS template,
               json_extract(snapshot, '$.evidence.submission.language') AS language,
               json_extract(snapshot, '$.evidence.blanks') AS blanks,
               json_extract(snapshot, '$.cards') AS cards FROM attempts
        WHERE rowid IN (SELECT min(rowid) FROM attempts GROUP BY question) ORDER BY rowid
    """):
        question = row["question"]
        try:
            blanks, cards = json.loads(row["blanks"]), json.loads(row["cards"])
            key = _exercise_key(row["language"], row["template"], blanks, cards)
            if key:
                aliases[question] = first.setdefault(key, question)
                if row["language"] == "c":
                    match = _c_line_key(row["template"], blanks, cards)
                    if match:
                        signature, whole = match
                        lines.setdefault(signature, {}).setdefault(whole, set()).add(aliases[question])
        except (KeyError, TypeError, ValueError, AttributeError, SyntaxError, tokenize.TokenError):
            continue
    # Never use an ambiguous whole-line recording to bridge different partial blanks.
    redirects = {}
    for groups in lines.values():
        if len(groups) == 2 and all(len(ids) == 1 for ids in groups.values()):
            redirects.setdefault(next(iter(groups[True])), set()).update(groups[False])
    for question, key in aliases.items():
        targets = redirects.get(key, ())
        if len(targets) == 1:
            aliases[question] = next(iter(targets))
    return aliases


def list_mistakes(settings):
    """Keep full source and runs out of the list."""
    if not settings.mistake_database_path.is_file():
        return []
    questions = {}
    with closing(_library_connection(settings)) as db:
        aliases = _question_keys(db)
        rows = db.execute("""
            SELECT a.question, a.submission_id, a.recorded_at, m.slot,
                   coalesce(json_extract(a.snapshot, '$.task.计算与统计口径'),
                            CASE WHEN json_type(a.snapshot, '$.task') = 'text'
                                 THEN json_extract(a.snapshot, '$.task') END, '') AS title,
                   json_extract(a.snapshot, '$.evidence.submission.language') AS language,
                   json_array_length(a.snapshot, '$.evidence.blanks') AS blanks,
                   json_extract(c.value, '$.answer') AS answer,
                   json_extract(c.value, '$.replacement') AS replacement,
                   json_extract(c.value, '$.verdict') AS verdict
            FROM attempts a JOIN mistakes m ON m.attempt = a.id
            JOIN json_each(a.snapshot, '$.cards') c ON json_extract(c.value, '$.id') = m.slot
            ORDER BY a.recorded_at DESC, a.rowid DESC, m.slot
        """)
        for row in rows:
            key = aliases.get(row["question"], row["question"])
            if key not in questions:
                questions[key] = dict(question=key, title=row["title"], language=row["language"],
                                      blanks=row["blanks"], attempts=[], cards={})
            item = questions[key]
            attempts = item["attempts"]
            if not attempts or attempts[-1]["id"] != row["submission_id"]:
                attempts.append(dict(id=row["submission_id"], created_at=row["recorded_at"]))
            slot = row["slot"]
            if slot not in item["cards"]:
                item["cards"][slot] = dict(id=slot, answer=row["answer"], replacement=row["replacement"],
                                           verdict=row["verdict"], occurrences=0)
            item["cards"][slot]["occurrences"] += 1
    for item in questions.values():
        item["cards"] = sorted(item["cards"].values(), key=lambda c: c["id"])
    return list(questions.values())


def mistake_attempt(settings, submission_id):
    if not settings.mistake_database_path.is_file():
        return None
    with closing(_library_connection(settings)) as db:
        row = db.execute("SELECT snapshot, recorded_at FROM attempts WHERE submission_id=?",
                         (submission_id,)).fetchone()
    if not row:
        return None
    snapshot = json.loads(row["snapshot"])
    # Early history tips counted template and photo IDs as different exercises.
    # Preserve the recorded occurrence count and leave the stored evidence intact.
    for card in snapshot.get("cards", []):
        if card.get("reminder"):
            card["reminder"] = re.sub(
                r"^本次之前，「([^」]+)」在 \d+ 道题中出现过 (\d+) 次。",
                r"本次之前，已收录 \2 处「\1」错误。", card["reminder"])
    return {**snapshot, "created_at": row["recorded_at"]}
