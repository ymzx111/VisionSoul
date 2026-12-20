"""离线演示与内容哈希回放端到端专项测试（真实本机 127.0.0.1 服务 + 真实 WASI 沙箱 + 隔离测试库）。"""
from __future__ import annotations

import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "demo_samples"
MANIFEST = DEMO_DIR / "manifest.json"
C_VIDEO = DEMO_DIR / "c_video_sum.mp4"
PY_IMAGE = DEMO_DIR / "python_fill_5_2.png"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class OfflineDemoE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.td = Path(cls._tmp.name)
        cls.port = _free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.hdr = {"Origin": cls.base}
        env = os.environ.copy()
        env.update(
            PORT=str(cls.port),
            MISTAKE_PROFILE="test",
            AUDIO_ENABLED="false",
            DEEPSEEK_API_KEY="",
            OFFLINE_DEMO_MANIFEST=str(MANIFEST),
            CHAT_DATABASE_PATH=str(cls.td / "chat.sqlite3"),
            ROLE_DATABASE_PATH=str(cls.td / "roles.sqlite3"),
            IMAGE_STORAGE_DIR=str(cls.td / "images"),
            VIDEO_STORAGE_DIR=str(cls.td / "videos"),
            LOCAL_SOURCE_WORKSPACE=str(cls.td / "workspace"),
        )
        cls.proc = subprocess.Popen(
            [
                sys.executable, "-B", "-c",
                "import uvicorn, sys; from app.services import local_ide; "
                "local_ide.show_sandbox_result=lambda *a, **kw: False; "
                "local_ide.editor_for=lambda *a: (None, 'IDE'); "
                "uvicorn.run('app.main:app', host='127.0.0.1', port=int(sys.argv[1]))",
                str(cls.port),
            ],
            cwd=str(ROOT / "backend"),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                r = httpx.get(f"{cls.base}/health", timeout=1.0)
                if r.status_code == 200:
                    return
            except Exception:
                time.sleep(0.25)
        cls.tearDownClass()
        raise RuntimeError("离线演示测试服务启动超时")

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "proc", None) and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait(timeout=5)
        if getattr(cls, "_tmp", None):
            cls._tmp.cleanup()

    def test_01_health_and_frontend_app(self) -> None:
        r_health = httpx.get(f"{self.base}/health", timeout=5.0)
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json().get("status"), "ok")
        r_app = httpx.get(f"{self.base}/app/", timeout=5.0)
        self.assertEqual(r_app.status_code, 200)
        self.assertIn("<!doctype html>", r_app.text.lower())

    def test_02_c_video_solve_and_manual_rerun(self) -> None:
        with httpx.Client(timeout=60.0) as client:
            with C_VIDEO.open("rb") as f:
                up = client.post(f"{self.base}/api/videos", headers=self.hdr, files={"file": (C_VIDEO.name, f, "video/mp4")})
            self.assertEqual(up.status_code, 201, up.text)
            vid = up.json()["video_id"]

            res = client.post(
                f"{self.base}/api/chat/messages",
                headers=self.hdr,
                json={"request_id": "a" * 32, "message": "", "space": "work", "video_id": vid, "open_in_ide": True},
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body.get("model"), "offline-demo-replay")
            ls = body.get("local_source") or {}
            pc = ls.get("python_check") or {}
            self.assertIn(pc.get("status"), {"passed", "awaiting_input"}, ls)
            self.assertTrue(pc.get("case_results") and all(c.get("status") == "passed" for c in pc["case_results"]))
            self.assertTrue(Path(ls["path"]).is_file())

            # 换一组新输入手动试跑（真实 WASI 沙箱重新执行）
            run_id = ls.get("sandbox_run_id") or ls.get("python_run_id")
            self.assertTrue(run_id, ls)
            rerun = client.post(
                f"{self.base}/api/chat/sandbox-runs",
                headers=self.hdr,
                json={"run_id": run_id, "stdin": "3\n10 5 8\n"},
            )
            self.assertEqual(rerun.status_code, 200, rerun.text)
            self.assertIn("偶数和: 18", rerun.json().get("stdout") or "")

    def test_03_python_image_fill_and_mistake_memory(self) -> None:
        with httpx.Client(timeout=60.0) as client:
            with PY_IMAGE.open("rb") as f:
                up = client.post(f"{self.base}/api/images", headers=self.hdr, files={"file": (PY_IMAGE.name, f, "image/png")})
            self.assertEqual(up.status_code, 201, up.text)
            iid = up.json()["image_id"]

            res = client.post(
                f"{self.base}/api/chat/messages",
                headers=self.hdr,
                json={"request_id": "b" * 32, "message": "", "space": "explain", "image_ids": [iid], "open_in_ide": True},
            )
            self.assertEqual(res.status_code, 200, res.text)
            ls = res.json().get("local_source") or {}
            self.assertEqual((ls.get("python_check") or {}).get("status"), "passed", ls)
            ev = ((ls.get("fill_review_view") or {}).get("evidence") or {})
            located = sorted(b["id"] for b in (ev.get("blanks") or []) if b.get("classification") == "located")
            self.assertEqual(located, [2, 4])

            stats = client.get(f"{self.base}/api/chat/mistake-stats", headers=self.hdr)
            self.assertEqual(stats.status_code, 200)
            self.assertEqual(stats.json().get("profile"), "test")
            self.assertGreaterEqual(stats.json().get("occurrences", 0), 2)

    def test_04_unknown_image_rejected(self) -> None:
        buf = io.BytesIO()
        Image.new("RGB", (320, 240), (240, 240, 240)).save(buf, format="PNG")
        buf.seek(0)
        with httpx.Client(timeout=30.0) as client:
            up = client.post(f"{self.base}/api/images", headers=self.hdr, files={"file": ("unknown.png", buf, "image/png")})
            self.assertEqual(up.status_code, 422)
            self.assertIn("离线演示模式", up.text)

    def test_05_altered_video_rejected(self) -> None:
        res = httpx.post(f"{self.base}/api/videos", headers=self.hdr,
                         files={"file": (C_VIDEO.name, C_VIDEO.read_bytes() + b"x", "video/mp4")})
        self.assertEqual(res.status_code, 422)

    def test_06_mixed_images_rejected(self) -> None:
        import base64
        from app.services.deepseek import DeepSeekError, _offline_demo_reply
        parts = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                  base64.b64encode(raw).decode()}} for raw in (PY_IMAGE.read_bytes(), b"other")]
        with self.assertRaises(DeepSeekError):
            _offline_demo_reply([{"role": "user", "content": parts}], MANIFEST)


if __name__ == "__main__":
    unittest.main()
