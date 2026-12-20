"""VisionSoul 显式离线演示入口（独立端口 18766、独立隔离存储、无需 API Key 与外网）。"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = int(os.environ.get("VISIONSOUL_DEMO_PORT", "18766"))
URL = f"http://{HOST}:{PORT}/app/"
INSTANCE = "demo-" + hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:12]
DEMO_STORAGE = ROOT / "backend" / "storage" / "demo"
DEMO_MANIFEST = ROOT / "demo_samples" / "manifest.json"


def ready() -> bool:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=1)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        if response.status != 200 or response.getheader("x-visionsoul-entry") != INSTANCE:
            return False
        if json.loads(response.read(8192)).get("status") != "ok":
            return False
        conn.request("GET", "/app/")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def show(open_browser: bool) -> None:
    print(f"[离线演示] 工作台已就绪：{URL}", flush=True)
    print(f"[离线演示] 演示样例目录：{ROOT / 'demo_samples'}", flush=True)
    print("[离线演示] 模式说明：使用预存模拟模型响应，WASI 沙箱实时编译运行，0 外部网络调用。", flush=True)
    if not open_browser:
        return
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if key not in os.environ:
            continue
        for path in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            browser = Path(os.environ[key]) / path
            if browser.is_file():
                try:
                    subprocess.Popen([str(browser), f"--app={URL}"])
                    return
                except OSError:
                    continue
    webbrowser.open(URL)


def wait_and_show(open_browser: bool) -> None:
    for _ in range(120):
        if ready():
            show(open_browser)
            return
        time.sleep(0.25)
    print(f"[离线演示] 工作台尚未就绪，请检查日志后访问 {URL}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="VisionSoul 离线演示工作台")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("缺少前端构建产物，请先双击「首次安装.cmd」完成安装。")
    if not DEMO_MANIFEST.is_file():
        raise SystemExit(f"缺少离线演示清单：{DEMO_MANIFEST}")

    with socket.socket() as probe:
        probe.settimeout(1)
        occupied = probe.connect_ex((HOST, PORT)) == 0
    if occupied:
        if ready():
            show(not args.no_browser)
            return
        raise SystemExit(
            f"端口 {PORT} 已被其他进程占用。为保护已有服务，离线演示不会自动终止占用进程；"
            f"请关闭占用程序，或设置环境变量 VISIONSOUL_DEMO_PORT 为其他空闲端口后重试。"
        )

    DEMO_STORAGE.mkdir(parents=True, exist_ok=True)
    import uvicorn

    os.chdir(ROOT / "backend")
    os.environ.update(
        PORT=str(PORT),
        MISTAKE_PROFILE="test",
        AUDIO_ENABLED="false",
        DEEPSEEK_API_KEY="",
        OFFLINE_DEMO_MANIFEST=str(DEMO_MANIFEST),
        CHAT_DATABASE_PATH=str(DEMO_STORAGE / "chat.sqlite3"),
        ROLE_DATABASE_PATH=str(DEMO_STORAGE / "roles.sqlite3"),
        IMAGE_STORAGE_DIR=str(DEMO_STORAGE / "images"),
        VIDEO_STORAGE_DIR=str(DEMO_STORAGE / "videos"),
        LOCAL_SOURCE_WORKSPACE=str(DEMO_STORAGE / "workspace"),
    )
    print(f"[离线演示] 启动 {URL}（隔离存储：{DEMO_STORAGE}）", flush=True)
    print("[离线演示] 请保留此窗口，按 Ctrl+C 停止服务。", flush=True)
    threading.Thread(target=wait_and_show, args=(not args.no_browser,), daemon=True).start()
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        app_dir=str(ROOT / "backend"),
        headers=[("x-visionsoul-entry", INSTANCE)],
    )


if __name__ == "__main__":
    main()
