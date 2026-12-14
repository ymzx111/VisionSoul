"""Local, append-only evidence for confirmed mistakes. Never scan historical chats."""
import hashlib
import json
import logging
import sqlite3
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
    for card in view["cards"]:
        slot = card["id"]
        row = rows.get(slot)
        if (not row or slot in view.get("provisional_ids", []) or card["classification"] != "located"
                or row["classification"] != "located" or row.get("attribution") == "combination"
                or not card.get("replacement") or card["answer"] != row["answer"]
                or card["answer"].strip() == card["replacement"].strip()):
            continue
        probe = row.get("supporting_run")
        if (isinstance(probe, int) and 0 < probe < len(runs)
                and probe in row["comparison_runs"] and slot in runs[probe]["compared"]):
            yield card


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
        if not passed or not cards:
            return

        from app.services.python_result_window import card_context, card_result

        submission = evidence["submission"]
        language = submission["language"]
        template = template.replace("\r\n", "\n").replace("\r", "\n")
        task = parse_task_checklist(reply) if reply else task_note
        if request_id:
            if passed is not runs[-1]:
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
