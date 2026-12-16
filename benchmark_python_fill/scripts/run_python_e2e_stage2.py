"""第二阶段：使用完全相同的原 10 道 Python 图片在重启后的 18769 隔离工作台执行真实端到端复测。"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "benchmark_python_fill"
GT_PATH = BASE_DIR / "ground_truth" / "problems.json"
IMG_DIR = BASE_DIR / "images"
RES_DIR = BASE_DIR / "results"
RES_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = RES_DIR / "python_e2e_stage2_10runs.json"
RAW_LOG = RES_DIR / "stage2_raw_model_calls.jsonl"
DB_PATH = ROOT / "backend" / "storage" / "test" / "p174" / "chat.sqlite3"

BASE_URL = "http://127.0.0.1:18769"
HEADERS = {"Origin": BASE_URL}


def read_raw_calls() -> list[dict]:
    if not RAW_LOG.exists():
        return []
    out = []
    for line in RAW_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            out.append({"raw": line})
    return out


def get_mistakes_snapshot(client: httpx.Client) -> dict:
    r1 = client.get(f"{BASE_URL}/api/chat/mistakes", headers=HEADERS, timeout=15.0)
    r1.raise_for_status()
    r2 = client.get(f"{BASE_URL}/api/chat/mistake-stats", headers=HEADERS, timeout=15.0)
    r2.raise_for_status()
    return {"mistakes": r1.json(), "stats": r2.json()}


def extract_submission_ids(mistakes_payload: dict) -> set[str]:
    ids: set[str] = set()
    for q in mistakes_payload.get("items", []):
        for att in q.get("attempts", []):
            sid = att.get("submission_id")
            if sid:
                ids.add(sid)
    return ids


def latest_assistant_msg_id(cid: str | None) -> int | None:
    if not cid or not DB_PATH.exists():
        return None
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT id FROM messages WHERE conversation_id = ? AND role = 'assistant' ORDER BY id DESC LIMIT 1",
        (cid,),
    ).fetchone()
    conn.close()
    return row[0] if row else None


def main() -> None:
    problems = json.loads(GT_PATH.read_text(encoding="utf-8"))
    results = []

    with httpx.Client(timeout=httpx.Timeout(180.0, connect=10.0)) as client:
        stats_resp = client.get(f"{BASE_URL}/api/chat/mistake-stats", headers=HEADERS)
        stats_resp.raise_for_status()
        stats0 = stats_resp.json()
        assert stats0.get("profile") == "test", f"拒绝测试：profile={stats0.get('profile')} != test"
        print(f"[STAGE2 ENV OK] profile={stats0.get('profile')} questions={stats0.get('questions')} attempts={stats0.get('attempts')} occurrences={stats0.get('occurrences')}")

        for p in problems:
            pid = p["id"]
            print(f"\n=== Stage2 Running {pid} ({p['problem_type']} | {p['style']}) ===")

            before_calls = read_raw_calls()
            before_snap = get_mistakes_snapshot(client)
            before_sids = extract_submission_ids(before_snap["mistakes"])

            image_ids: list[str] = []
            for fname in p["image_files"]:
                fpath = IMG_DIR / fname
                with fpath.open("rb") as f:
                    up = client.post(
                        f"{BASE_URL}/api/images",
                        headers=HEADERS,
                        files={"file": (fname, f, "image/png")},
                    )
                up.raise_for_status()
                image_ids.append(up.json()["image_id"])

            req_id = uuid.uuid4().hex
            payload = {
                "conversation_id": None,
                "request_id": req_id,
                "message": "",
                "space": "explain",
                "open_in_ide": True,
                "image_id": image_ids[0],
                "image_ids": image_ids,
            }

            t0 = time.perf_counter()
            http_status = None
            resp_json = None
            error_text = None
            try:
                resp = client.post(f"{BASE_URL}/api/chat/messages", headers=HEADERS, json=payload)
                http_status = resp.status_code
                try:
                    resp_json = resp.json()
                except Exception:
                    error_text = resp.text[:1000]
            except Exception as exc:
                error_text = f"{type(exc).__name__}: {exc}"
            total_sec = round(time.perf_counter() - t0, 3)

            after_calls = read_raw_calls()
            delta_calls = after_calls[len(before_calls):]

            after_snap = get_mistakes_snapshot(client)
            after_sids = extract_submission_ids(after_snap["mistakes"])
            new_sids = sorted(after_sids - before_sids)

            new_mistake_details = []
            for sid in new_sids:
                dr = client.get(f"{BASE_URL}/api/chat/mistakes/{sid}", headers=HEADERS)
                if dr.status_code == 200:
                    new_mistake_details.append(dr.json())

            cid = (resp_json or {}).get("conversation_id")
            msg_id = latest_assistant_msg_id(cid)
            ls = (resp_json or {}).get("local_source") or {}
            pc = ls.get("python_check") or {}
            frv = ls.get("fill_review_view") or {}
            ev = frv.get("evidence") or {}
            usage = (resp_json or {}).get("usage") or {}
            model_sec = round(sum(c.get("elapsed_sec") or 0 for c in delta_calls), 3)

            print(
                f"  HTTP={http_status} msg_id={msg_id} total={total_sec}s model={model_sec}s calls={len(delta_calls)} "
                f"tokens={usage.get('total_tokens')} pc={pc.get('status')} new_mistakes={len(new_sids)}"
            )
            if ev:
                runs_info = [(x.get("label"), x.get("status"), x.get("elapsed_ms")) for x in (ev.get("runs") or [])]
                blanks_info = [(b.get("id"), b.get("attribution"), b.get("answer")) for b in (ev.get("blanks") or [])]
                print(f"  runs={runs_info}")
                print(f"  blanks={blanks_info}")
            elif ls.get("fill_review"):
                print(f"  fill_review={ls.get('fill_review')[:1]}")

            record = {
                "id": pid,
                "title": p["title"],
                "problem_type": p["problem_type"],
                "style": p["style"],
                "image_files": p["image_files"],
                "image_ids": image_ids,
                "request_id": req_id,
                "conversation_id": cid,
                "msg_id": msg_id,
                "http_status": http_status,
                "total_sec": total_sec,
                "model_sec": model_sec,
                "error_text": error_text,
                "delta_calls": delta_calls,
                "response": resp_json,
                "new_mistake_sids": new_sids,
                "new_mistake_details": new_mistake_details,
                "stats_before": {
                    "questions": before_snap["stats"].get("questions"),
                    "attempts": before_snap["stats"].get("attempts"),
                    "occurrences": before_snap["stats"].get("occurrences"),
                },
                "stats_after": {
                    "questions": after_snap["stats"].get("questions"),
                    "attempts": after_snap["stats"].get("attempts"),
                    "occurrences": after_snap["stats"].get("occurrences"),
                },
            }
            results.append(record)
            OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

            if http_status in {401, 402, 429} or (error_text and "balance" in error_text.lower()):
                print(f"[STOP] 遇到鉴权/限流/余额异常: HTTP={http_status} {error_text}")
                break

    print(f"\nDone! Saved {len(results)} Stage2 runs to {OUT_PATH}")


if __name__ == "__main__":
    main()
