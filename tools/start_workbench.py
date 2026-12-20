"""Windows 日常工作台。测试工作台仍由 start_test_workbench.py 单独启动。"""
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
HOST, PORT = "127.0.0.1", 8765
URL = f"http://{HOST}:{PORT}/app/"
# 只复用同目录、同一日常入口启动的服务，避免误开其他工作树或测试库。
INSTANCE = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:16]


def ready():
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


def show(open_browser):
    print(f"工作台已就绪 {URL}", flush=True)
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


def wait_and_show(open_browser):
    for _ in range(120):
        if ready():
            show(open_browser)
            return
        time.sleep(0.25)
    print(f"工作台尚未就绪，请检查启动日志后访问 {URL}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with socket.socket() as probe:
        probe.settimeout(1)
        occupied = probe.connect_ex((HOST, PORT)) == 0
    if occupied:
        if not ready():
            raise SystemExit(f"{PORT} 已被其他服务占用或仍在启动。请稍后重试，或先关闭旧服务。")
        show(not args.no_browser)
        return
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("缺少前端页面，请按 README.md 在 frontend 目录构建后重试。")
    import uvicorn

    os.chdir(ROOT / "backend")
    os.environ.update(PORT=str(PORT), MISTAKE_PROFILE="personal")
    print(f"启动 {URL}  请保留此窗口，按 Ctrl+C 停止。", flush=True)
    threading.Thread(target=wait_and_show, args=(not args.no_browser,), daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT, app_dir=str(ROOT / "backend"),
                headers=[("x-visionsoul-entry", INSTANCE)])


if __name__ == "__main__":
    main()
