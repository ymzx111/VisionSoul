"""启动 18770 隔离测试工作台（P199 B组：高清首读实验，零正式业务代码修改）。

仅在当前实验进程内临时替换：
1. 拦截 VideoService._observe 记录当前视频目录与 reread 状态；
2. 拦截 DeepSeekClient.complete：当首轮视频讲解（reread=False）发送 detail=low 的
   frame-{i}.jpg 时，按完全相同的帧编号与时间点替换为原视频原生高清帧 detail-{i}.jpg
   （1280x720 JPEG q=90）并设 detail="high"；
3. 完整记录每次请求的帧数、时间点、真实分辨率、detail、字节大小、首读/重试/复核角色、
   Token 用量、耗时及原始回复到 benchmark_video_fill/ab_detail/logs/b_group_raw_calls.jsonl。
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.services.deepseek import DeepSeekClient
from app.services.videos import VideoService, video_directory

AB_DIR = ROOT / "benchmark_video_fill" / "ab_detail"
LOG_DIR = AB_DIR / "logs"
EVIDENCE_DIR = AB_DIR / "frame_evidence"
LOG_DIR.mkdir(parents=True, exist_ok=True)
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
RAW_LOG = LOG_DIR / "b_group_raw_calls.jsonl"

_tls = threading.local()
_FRAME_LABEL_RE = re.compile(r"^(\d+)@(\S+)")

_orig_observe = VideoService._observe
_orig_complete = DeepSeekClient.complete


def _inspect_b64_jpeg(data_url: str) -> dict:
    b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
    raw = base64.b64decode(b64)
    with Image.open(io.BytesIO(raw)) as im:
        w, h = im.size
    return {"width": w, "height": h, "bytes": len(raw)}


def _wrapped_observe(self, info, *args, **kwargs):
    stack = getattr(_tls, "obs_stack", None)
    if stack is None:
        stack = []
        _tls.obs_stack = stack
    reread = bool(kwargs.get("reread", False))
    directory = video_directory(info.video_id, self.settings)
    ctx = {
        "video_id": info.video_id,
        "directory": directory,
        "reread": reread,
        "duration_seconds": info.duration_seconds,
        "explain_code": bool(getattr(self, "explain_code", False)),
        "call_seq": 0,
    }
    stack.append(ctx)
    try:
        return _orig_observe(self, info, *args, **kwargs)
    finally:
        stack.pop()


def _wrapped_complete(self, messages, *args, **kwargs):
    stack = getattr(_tls, "obs_stack", None) or []
    ctx = stack[-1] if stack else None
    call_role = "unknown"
    upgraded_count = 0
    frame_records = []

    if ctx is not None:
        ctx["call_seq"] += 1
        if ctx["reread"]:
            call_role = "reread" if ctx["call_seq"] == 1 else "reread_retry"
        else:
            call_role = "first_read" if ctx["call_seq"] == 1 else "delivery_retry"

    # 遍历 user message 中的多模态 parts；若为首轮讲解且原为 low，则替换为原生 detail-{i}.jpg + high
    new_messages = messages
    if ctx is not None and ctx["explain_code"]:
        new_messages = []
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                new_messages.append(msg)
                continue
            new_parts = []
            last_label = ""
            for part in content:
                if part.get("type") == "text":
                    last_label = part.get("text", "")
                    new_parts.append(part)
                    continue
                if part.get("type") == "image_url":
                    img_obj = dict(part["image_url"])
                    orig_detail = img_obj.get("detail")
                    m = _FRAME_LABEL_RE.match(last_label.strip())
                    f_idx = int(m.group(1)) if m else None
                    f_time = m.group(2) if m else ""
                    upgraded = False
                    if (not ctx["reread"]) and orig_detail == "low" and f_idx is not None:
                        hq_path = ctx["directory"] / f"detail-{f_idx}.jpg"
                        if hq_path.is_file():
                            hq_bytes = hq_path.read_bytes()
                            img_obj["url"] = "data:image/jpeg;base64," + base64.b64encode(hq_bytes).decode("ascii")
                            img_obj["detail"] = "high"
                            upgraded = True
                            upgraded_count += 1
                    meta = _inspect_b64_jpeg(img_obj["url"])
                    frame_records.append({
                        "index": f_idx,
                        "time_label": f_time,
                        "orig_detail": orig_detail,
                        "sent_detail": img_obj.get("detail"),
                        "upgraded": upgraded,
                        **meta,
                    })
                    new_parts.append({"type": "image_url", "image_url": img_obj})
                    continue
                new_parts.append(part)
            new_messages.append({**msg, "content": new_parts})

        # 为每段视频保存一次首读第 0 帧的 A(low) vs B(high) 实体图像证据
        if call_role == "first_read" and frame_records:
            vid_short = ctx["video_id"][:12]
            ev_hq = EVIDENCE_DIR / f"{vid_short}_frame0_B_high.jpg"
            ev_lq = EVIDENCE_DIR / f"{vid_short}_frame0_A_low.jpg"
            src_hq = ctx["directory"] / "detail-0.jpg"
            src_lq = ctx["directory"] / "frame-0.jpg"
            if src_hq.is_file() and not ev_hq.exists():
                ev_hq.write_bytes(src_hq.read_bytes())
            if src_lq.is_file() and not ev_lq.exists():
                ev_lq.write_bytes(src_lq.read_bytes())

    low_n = sum(1 for r in frame_records if r["sent_detail"] == "low")
    high_n = sum(1 for r in frame_records if r["sent_detail"] == "high")
    raw_rec = {
        "ts": time.time(),
        "video_id": ctx["video_id"] if ctx else None,
        "call_role": call_role,
        "reread": ctx["reread"] if ctx else False,
        "low": low_n,
        "high": high_n,
        "upgraded_from_low": upgraded_count,
        "frames": frame_records,
    }
    t0 = time.perf_counter()
    try:
        resp = _orig_complete(self, new_messages, *args, **kwargs)
        raw_rec["elapsed_sec"] = round(time.perf_counter() - t0, 3)
        raw_rec["model"] = resp.model
        raw_rec["truncated"] = resp.truncated
        if resp.usage:
            raw_rec["usage"] = resp.usage.model_dump()
        raw_rec["raw_answer"] = resp.answer
        return resp
    except Exception as exc:
        raw_rec["elapsed_sec"] = round(time.perf_counter() - t0, 3)
        raw_rec["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        with RAW_LOG.open("a", encoding="utf-8") as f:
            print(json.dumps(raw_rec, ensure_ascii=False), file=f)


VideoService._observe = _wrapped_observe
DeepSeekClient.complete = _wrapped_complete


if __name__ == "__main__":
    import uvicorn

    root = BACKEND / "storage" / "test" / "p199"
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        MISTAKE_PROFILE="test",
        PORT="18770",
        CHAT_DATABASE_PATH=str(root / "chat.sqlite3"),
        ROLE_DATABASE_PATH=str(root / "roles.sqlite3"),
        LOCAL_SOURCE_WORKSPACE=str(root / "workspace"),
        IMAGE_STORAGE_DIR=str(root / "images"),
        VIDEO_STORAGE_DIR=str(root / "videos"),
    )
    uvicorn.run("app.main:app", app_dir=str(BACKEND), host="127.0.0.1", port=18770)
