"""通过 18769 隔离测试工作台执行 10 道 Python 基础题真实端到端摸底验收。"""
from __future__ import annotations

import json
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
OUT_PATH = RES_DIR / "python_e2e_10runs.json"
CALLS_LOG = ROOT / ".cache" / "p174-calls.jsonl"

BASE_URL = "http://127.0.0.1:18769"
HEADERS = {"Origin": BASE_URL}


def read_calls_lines() -> list[dict]:
    if not CALLS_LOG.exists():
        return []
    out = []
    for line in CALLS_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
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


def main() -> None:
    problems = json.loads(GT_PATH.read_text(encoding="utf-8"))
    results = []

    with httpx.Client(timeout=httpx.Timeout(180.0, connect=10.0)) as client:
        # 1. 环境隔离检查
        stats_resp = client.get(f"{BASE_URL}/api/chat/mistake-stats", headers=HEADERS)
        stats_resp.raise_for_status()
        stats0 = stats_resp.json()
        assert stats0.get("profile") == "test", f"拒绝测试：profile={stats0.get('profile')} != test"
        print(f"[ENV OK] profile={stats0.get('profile')} questions={stats0.get('questions')} attempts={stats0.get('attempts')} occurrences={stats0.get('occurrences')}")

        for p in problems:
            pid = p["id"]
            print(f"\n=== Running {pid} ({p['problem_type']} | {p['style']}) ===")

            before_calls = read_calls_lines()
            before_snap = get_mistakes_snapshot(client)
            before_sids = extract_submission_ids(before_snap["mistakes"])

            # 上传图片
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

            after_calls = read_calls_lines()
            delta_calls = after_calls[len(before_calls):]

            after_snap = get_mistakes_snapshot(client)
            after_sids = extract_submission_ids(after_snap["mistakes"])
            new_sids = sorted(after_sids - before_sids)

            new_mistake_details = []
            for sid in new_sids:
                dr = client.get(f"{BASE_URL}/api/chat/mistakes/{sid}", headers=HEADERS)
                if dr.status_code == 200:
                    new_mistake_details.append(dr.json())

            # 简要终端回显
            ls = (resp_json or {}).get("local_source") or {}
            pc = ls.get("python_check") or {}
            frv = ls.get("fill_review_view") or {}
            ev = frv.get("evidence") or {}
            usage = (resp_json or {}).get("usage") or {}
            print(
                f"  HTTP={http_status} total={total_sec}s calls={len(delta_calls)} "
                f"tokens={usage.get('total_tokens')} (in={usage.get('prompt_tokens')}, out={usage.get('completion_tokens')})"
            )
            print(
                f"  source_path={ls.get('path')} ide={ls.get('ide')} desktop_opened={ls.get('desktop_result_opened')} "
                f"python_check={pc.get('status')}"
            )
            if ev:
                slots = ev.get("blanks") or []
                print(
                    f"  fill_lang={ev.get('submission', {}).get('language')} slots={len(slots)} "
                    f"runs={[(r.get('label'), r.get('status'), r.get('elapsed_ms')) for r in (ev.get('runs') or [])]}"
                )
                print(
                    f"  cards={[(c.get('number'), c.get('status'), c.get('answer'), c.get('replacement')) for c in (frv.get('cards') or [])]}"
                )
            print(f"  new_mistakes={new_sids}")

            record = {
                "id": pid,
                "title": p["title"],
                "problem_type": p["problem_type"],
                "style": p["style"],
                "image_files": p["image_files"],
                "image_ids": image_ids,
                "request_id": req_id,
                "http_status": http_status,
                "total_sec": total_sec,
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

            # 若遇余额不足或服务不可用则立即停止
            if http_status in {401, 402, 429} or (error_text and "balance" in error_text.lower()):
                print(f"[STOP] 遇到接口鉴权/限流/余额异常: HTTP={http_status} {error_text}")
                break

    print(f"\nDone! Saved {len(results)} runs to {OUT_PATH}")


if __name__ == "__main__":
    main()
