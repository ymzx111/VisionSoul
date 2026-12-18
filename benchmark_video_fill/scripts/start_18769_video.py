"""启动 18769 隔离测试工作台（基线 05bb049 零业务代码改动，独立记录每次视频模型调用的 low/high 帧数与原始回复）。"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.services.deepseek import DeepSeekClient

LOG_DIR = ROOT / "benchmark_video_fill" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
RAW_LOG = LOG_DIR / "video_raw_model_calls.jsonl"
P174_LOG = ROOT / ".cache" / "p174-calls.jsonl"

_orig_complete = DeepSeekClient.complete


def _logged_complete(self, messages, *args, **kw):
    levels = [
        p["image_url"].get("detail")
        for m in messages
        if isinstance(m.get("content"), list)
        for p in m["content"]
        if p.get("type") == "image_url"
    ]
    t0 = time.perf_counter()
    low_n = levels.count("low")
    high_n = levels.count("high")
    info = {"low": low_n, "high": high_n, "tokens": None}
    raw_rec = {"low": low_n, "high": high_n, "ts": time.time()}
    try:
        r = _orig_complete(self, messages, *args, **kw)
        raw_rec["elapsed_sec"] = round(time.perf_counter() - t0, 3)
        raw_rec["model"] = r.model
        raw_rec["truncated"] = r.truncated
        if r.usage:
            info["tokens"] = r.usage.total_tokens
            raw_rec["usage"] = r.usage.model_dump()
        raw_rec["raw_answer"] = r.answer
        return r
    except Exception as exc:
        raw_rec["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        with P174_LOG.open("a", encoding="utf-8") as f:
            print(json.dumps(info, ensure_ascii=False), file=f)
        with RAW_LOG.open("a", encoding="utf-8") as f:
            print(json.dumps(raw_rec, ensure_ascii=False), file=f)


DeepSeekClient.complete = _logged_complete


if __name__ == "__main__":
    import uvicorn

    root = BACKEND / "storage" / "test" / "p174"
    os.environ.update(
        MISTAKE_PROFILE="test",
        PORT="18769",
        CHAT_DATABASE_PATH=str(root / "chat.sqlite3"),
        ROLE_DATABASE_PATH=str(root / "roles.sqlite3"),
        LOCAL_SOURCE_WORKSPACE=str(root / "workspace"),
        IMAGE_STORAGE_DIR=str(root / "images"),
        VIDEO_STORAGE_DIR=str(root / "videos"),
    )
    uvicorn.run("app.main:app", app_dir=str(BACKEND), host="127.0.0.1", port=18769)
