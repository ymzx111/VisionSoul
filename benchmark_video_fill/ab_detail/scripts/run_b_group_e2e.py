"""P199 B组（高清首读）8段指定原视频真实端到端测试脚本（端口 18770，独立测试库 p199）。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = ROOT / "benchmark_video_fill"
AB_DIR = BASE_DIR / "ab_detail"
RES_DIR = AB_DIR / "results"
RES_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = RES_DIR / "b_group_e2e_8runs.json"
RAW_LOG = AB_DIR / "logs" / "b_group_raw_calls.jsonl"
VID_DIR = BASE_DIR / "videos"
MANIFEST_PATH = VID_DIR / "manifest.json"
DB_PATH = ROOT / "backend" / "storage" / "test" / "p199" / "chat.sqlite3"
PROD_DB = ROOT / "backend" / "storage" / "mistakes.sqlite3"

BASE_URL = "http://127.0.0.1:18770"
HEADERS = {"Origin": BASE_URL}

TARGET_VIDS = ["C01_A", "C02_A", "C03_B", "C04_B", "PY01_A", "PY03_B", "PY04_A", "PY05_A"]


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
    manifest = {m["vid"]: m for m in json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))}
    prod_sha_before = hashlib.sha256(PROD_DB.read_bytes()).hexdigest() if PROD_DB.exists() else None
    results = []

    with httpx.Client(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        stats0 = get_stats(client)
        assert stats0.get("profile") == "test", f"拒绝测试：profile={stats0.get('profile')} != test"
        print(
            f"[P199 B-GROUP ENV OK] url={BASE_URL} profile={stats0.get('profile')} "
            f"questions={stats0.get('questions')} attempts={stats0.get('attempts')} occurrences={stats0.get('occurrences')} "
            f"prod_sha={prod_sha_before[:12] if prod_sha_before else 'NONE'}"
        )

        for idx, vid in enumerate(TARGET_VIDS, 1):
            item = manifest[vid]
            mp4_path = VID_DIR / item["mp4_file"]
            sha_now = hashlib.sha256(mp4_path.read_bytes()).hexdigest()
            assert sha_now == item["sha256"], f"{vid} SHA256 不一致！"

            print(f"\n=== [B组 {idx:02d}/08] {vid} ({item['language']} | {item['duration']}s | {item['mode']}) ===")
            before_calls = read_raw_calls()
            before_stats = get_stats(client)

            # 1) 上传原视频（本地抽帧）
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

            # 2) 提交独立新会话的视频讲解请求
            req_id = uuid.uuid4().hex
            payload = {
                "conversation_id": None,
                "request_id": req_id,
                "message": "",
                "space": "explain",
                "open_in_ide": True,
                "video_id": video_id,
            }
            t_chat = time.perf_counter()
            resp = client.post(f"{BASE_URL}/api/chat/messages", headers=HEADERS, json=payload)
            chat_sec = round(time.perf_counter() - t_chat, 3)

            after_calls = read_raw_calls()
            delta_calls = after_calls[len(before_calls):]
            after_stats = get_stats(client)

            resp_json = None
            err_text = None
            cid = None
            if resp.status_code == 200:
                resp_json = resp.json()
                cid = resp_json.get("conversation_id")
            else:
                err_text = resp.text[:1000]

            msg_id = latest_assistant_msg_id(cid)
            model_sec = round(sum(c.get("elapsed_sec", 0.0) for c in delta_calls), 3)
            sandbox_and_other_sec = round(max(0.0, chat_sec - model_sec), 3)
            tot_tokens = sum((c.get("usage") or {}).get("total_tokens", 0) for c in delta_calls)
            first_call = delta_calls[0] if delta_calls else {}
            first_frames = first_call.get("frames") or []
            res_str = f"{first_frames[0]['width']}x{first_frames[0]['height']}" if first_frames else "N/A"

            rec = {
                "vid": vid,
                "pid": item["pid"],
                "group": item["group"],
                "language": item["language"],
                "duration": item["duration"],
                "mode": item["mode"],
                "dark": item["dark"],
                "desc": item["desc"],
                "resolution": item["resolution"],
                "sha256": sha_now,
                "video_id": video_id,
                "sampled_frames": sampled_frames,
                "upload_sec": upload_sec,
                "request_id": req_id,
                "conversation_id": cid,
                "msg_id": msg_id,
                "http_status": resp.status_code,
                "total_sec": chat_sec,
                "model_sec": model_sec,
                "backend_other_sec": sandbox_and_other_sec,
                "error_text": err_text,
                "delta_calls": delta_calls,
                "response": resp_json,
                "stats_before": before_stats,
                "stats_after": after_stats,
            }
            results.append(rec)
            OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

            # 打印简明实时进度
            ld = (resp_json or {}).get("local_delivery") or {}
            fa = ld.get("fill_analysis") or {}
            located = [b["id"] for b in (fa.get("blanks") or []) if b.get("status") == "located"]
            cand = [b["id"] for b in (fa.get("blanks") or []) if b.get("status") == "candidate"]
            corr = (fa.get("corrected_run") or {}).get("status") or (ld.get("sandbox") or {}).get("status")
            print(
                f"  HTTP={resp.status_code} | msg_id={msg_id} | calls={len(delta_calls)} "
                f"| call1(H={first_call.get('high',0)},L={first_call.get('low',0)},res={res_str}) "
                f"| tok={tot_tokens} | chat={chat_sec}s (model={model_sec}s, up={upload_sec}s) "
                f"| located={located} cand={cand} corr={corr}"
            )
            if err_text:
                print(f"  [ERR] {err_text[:240]}")

    prod_sha_after = hashlib.sha256(PROD_DB.read_bytes()).hexdigest() if PROD_DB.exists() else None
    print(f"\n[DONE] B组 8/8 完成 -> {OUT_PATH}")
    print(f"[PROD DB SHA256] before={prod_sha_before} after={prod_sha_after} match={prod_sha_before == prod_sha_after}")


if __name__ == "__main__":
    main()
