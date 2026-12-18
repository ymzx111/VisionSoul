"""在 18769 隔离测试工作台执行 20 段视频（先 10 段 A 组，再 10 段 B 组）真实端到端验收。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "benchmark_video_fill"
MANIFEST_PATH = BASE_DIR / "videos" / "manifest.json"
VID_DIR = BASE_DIR / "videos"
RES_DIR = BASE_DIR / "results"
RES_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = RES_DIR / "video_e2e_20runs.json"
RAW_LOG = BASE_DIR / "logs" / "video_raw_model_calls.jsonl"
DB_PATH = ROOT / "backend" / "storage" / "test" / "p174" / "chat.sqlite3"
PROD_DB = ROOT / "backend" / "storage" / "mistakes.sqlite3"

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


def get_stats(client: httpx.Client) -> dict:
    r = client.get(f"{BASE_URL}/api/chat/mistake-stats", headers=HEADERS, timeout=15.0)
    r.raise_for_status()
    return r.json()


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
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    # 先跑 10 道 A 组，再跑 10 道 B 组
    ordered = [m for m in manifest if m["group"] == "A"] + [m for m in manifest if m["group"] == "B"]
    assert len(ordered) == 20

    prod_sha_before = hashlib.sha256(PROD_DB.read_bytes()).hexdigest() if PROD_DB.exists() else None
    results = []

    with httpx.Client(timeout=httpx.Timeout(240.0, connect=10.0)) as client:
        stats0 = get_stats(client)
        assert stats0.get("profile") == "test", f"拒绝测试：profile={stats0.get('profile')} != test"
        print(
            f"[VIDEO ENV OK] profile={stats0.get('profile')} "
            f"questions={stats0.get('questions')} attempts={stats0.get('attempts')} occurrences={stats0.get('occurrences')} "
            f"prod_sha={prod_sha_before[:12] if prod_sha_before else 'NONE'}"
        )

        for idx, item in enumerate(ordered, 1):
            vid = item["vid"]
            mp4_path = VID_DIR / item["mp4_file"]
            print(f"\n=== [{idx:02d}/20] {vid} ({item['language']} | {item['duration']}s | {item['mode']}) ===")

            before_calls = read_raw_calls()
            before_stats = get_stats(client)

            # 1) 上传视频（本地抽帧，不调用模型）
            t_up = time.perf_counter()
            with mp4_path.open("rb") as f:
                up_resp = client.post(
                    f"{BASE_URL}/api/videos",
                    headers=HEADERS,
                    files={"file": (item["mp4_file"], f, "video/mp4")},
                )
            upload_sec = round(time.perf_counter() - t_up, 3)
            if up_resp.status_code not in (200, 201):
                print(f"  [UPLOAD FAIL] HTTP={up_resp.status_code} {up_resp.text[:300]}")
                results.append({
                    **item, "upload_http": up_resp.status_code, "upload_sec": upload_sec,
                    "http_status": None, "error_text": up_resp.text[:500],
                    "delta_calls": [], "stats_before": before_stats, "stats_after": before_stats,
                })
                OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                continue

            up_json = up_resp.json()
            video_id = up_json["video_id"]
            sampled_frames = len(up_json.get("frames") or [])

            # 2) 调用讲解模式真实业务链路
            req_id = uuid.uuid4().hex
            payload = {
                "conversation_id": None,
                "request_id": req_id,
                "message": "",
                "space": "explain",
                "open_in_ide": True,
                "video_id": video_id,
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
            after_stats = get_stats(client)

            cid = (resp_json or {}).get("conversation_id")
            msg_id = latest_assistant_msg_id(cid)
            ls = (resp_json or {}).get("local_source") or {}
            pc = ls.get("python_check") or {}
            frv = ls.get("fill_review_view") or {}
            ev = frv.get("evidence") or {}
            runs = ev.get("runs") or []
            blanks = ev.get("blanks") or []

            low_sum = sum(c.get("low") or 0 for c in delta_calls)
            high_sum = sum(c.get("high") or 0 for c in delta_calls)
            tok_sum = sum((c.get("usage") or {}).get("total_tokens") or 0 for c in delta_calls)
            model_sec = round(sum(c.get("elapsed_sec") or 0 for c in delta_calls), 3)
            occ_delta = (after_stats.get("occurrences") or 0) - (before_stats.get("occurrences") or 0)
            att_delta = (after_stats.get("attempts") or 0) - (before_stats.get("attempts") or 0)

            print(
                f"  HTTP={http_status} msg={msg_id} up={upload_sec}s(frames={sampled_frames}) "
                f"tot={total_sec}s mdl={model_sec}s calls={len(delta_calls)} "
                f"frames(low={low_sum},high={high_sum}) tok={tok_sum} "
                f"pc={pc.get('status')} +bank=({att_delta}att,{occ_delta}occ)"
            )
            if blanks:
                print(f"  runs={[(x.get('label'), x.get('status'), x.get('reused', False)) for x in runs]}")
                print(f"  blanks={[(b.get('id'), b.get('classification'), b.get('answer')) for b in blanks]}")
            elif ls.get("fill_review"):
                print(f"  fill_review={ls.get('fill_review')[:1]}")
            elif http_status != 200:
                print(f"  error={str(resp_json or error_text)[:220]}")

            record = {
                "vid": vid,
                "pid": item["pid"],
                "group": item["group"],
                "language": item["language"],
                "duration": item["duration"],
                "mode": item["mode"],
                "dark": item["dark"],
                "desc": item["desc"],
                "resolution": item["resolution"],
                "sha256": item["sha256"],
                "video_id": video_id,
                "sampled_frames": sampled_frames,
                "upload_sec": upload_sec,
                "request_id": req_id,
                "conversation_id": cid,
                "msg_id": msg_id,
                "http_status": http_status,
                "total_sec": total_sec,
                "model_sec": model_sec,
                "error_text": error_text,
                "delta_calls": delta_calls,
                "response": resp_json,
                "stats_before": {
                    "questions": before_stats.get("questions"),
                    "attempts": before_stats.get("attempts"),
                    "occurrences": before_stats.get("occurrences"),
                },
                "stats_after": {
                    "questions": after_stats.get("questions"),
                    "attempts": after_stats.get("attempts"),
                    "occurrences": after_stats.get("occurrences"),
                },
            }
            results.append(record)
            OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

            if http_status in {401, 402, 429} or (error_text and "balance" in error_text.lower()):
                print(f"[STOP] 遇到鉴权/限流/余额异常: HTTP={http_status} {error_text}")
                break

    prod_sha_after = hashlib.sha256(PROD_DB.read_bytes()).hexdigest() if PROD_DB.exists() else None
    print(f"\nDone! Saved {len(results)} video runs to {OUT_PATH}")
    print(f"Prod DB SHA256 before={prod_sha_before} after={prod_sha_after} MATCH={prod_sha_before == prod_sha_after}")


if __name__ == "__main__":
    main()
