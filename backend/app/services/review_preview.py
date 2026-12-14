"""Read one verified review from local explanation history, without importing it as a mistake."""
import json

from app.services.source_files import parse_generated_code_or_infer, parse_task_checklist


def latest_preview(store):
    # Avoid returning the complete chat, local paths, or unrelated media metadata.
    with store.connection() as db:
        row = db.execute("""
            SELECT json_extract(r.response_json, '$.local_source.fill_review_view') AS review,
                   m.content, m.created_at
            FROM completed_requests r
            JOIN conversations c ON c.id=r.conversation_id
            JOIN messages m ON m.conversation_id=c.id
                AND m.id=json_extract(r.response_json, '$.assistant_message.id')
            WHERE c.space='explain' AND m.role='assistant'
              AND json_extract(r.response_json, '$.local_source.python_check.status')='passed'
              AND EXISTS (SELECT 1 FROM json_each(r.response_json, '$.local_source.fill_review_view.cards') card
                          WHERE json_extract(card.value,'$.classification')='located')
            ORDER BY m.id DESC LIMIT 1
        """).fetchone()
    if not row:
        return None
    from app.services.python_result_window import card_context, card_result

    view = json.loads(row["review"])
    evidence = view.get("evidence") or {}
    source = evidence.get("source", "")
    runs = evidence.get("runs", [])
    if not source or not runs or runs[-1].get("status") != "passed":
        return None
    lines = source.splitlines()
    cards = []
    for card in view["cards"]:
        if card.get("classification") != "located" or card["id"] in view.get("provisional_ids", []):
            continue
        cards.append({**card, "context": card.get("ai_context") or card_context(card, lines),
                      "result": card_result(card, runs, lines)})
    if not cards:
        return None
    task = parse_task_checklist(row["content"]) or {}
    try:
        _, corrected = parse_generated_code_or_infer(row["content"])
    except ValueError:
        corrected = ""
    return dict(created_at=row["created_at"], task=task, corrected=corrected, cards=cards,
                evidence=evidence, details=view.get("details", ""), summary=view["summary"])
