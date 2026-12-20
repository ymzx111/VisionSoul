"""VisionSoul 首次安装与幂等环境校验脚本（仅作用于当前项目目录）。"""
from __future__ import annotations

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VENV_DIR = ROOT / ".venv"
VENV_PY = VENV_DIR / "Scripts" / "python.exe"
PY_WASM = ROOT / "backend" / "storage" / "sandbox-runtime" / "3.13.17" / "python.wasm"
C_BUNDLE = ROOT / "backend" / "storage" / "sandbox-runtime" / "c" / "yowasp" / "package" / "gen" / "bundle.js"
ENV_FILE = ROOT / "backend" / ".env"
ENV_EXAMPLE = ROOT / "backend" / ".env.example"


def run_step(title: str, cmd: list[str], *, cwd: Path = ROOT) -> None:
    print(f"\n==> {title}", flush=True)
    print("    命令:", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=str(cwd))
    if proc.returncode != 0:
        raise SystemExit(f"[失败] 步骤「{title}」退出码为 {proc.returncode}。可排查网络或环境后重试。")


def check_environment() -> tuple[str, str]:
    print("==> 1/6 检查本机基础环境", flush=True)
    if sys.version_info[:2] != (3, 13):
        raise SystemExit(f"需要 Python 3.13，当前为 {sys.version.split()[0]}。")
    if platform.architecture()[0] != "64bit":
        raise SystemExit("需要 64 位 Python 3.13。")
    try:
        import tkinter  # noqa: F401
    except Exception:
        print("[提示] 未检测到 Tcl/Tk，桌面弹窗将自动回退为浏览器查看。", flush=True)

    node_bin = shutil.which("node")
    npm_bin = shutil.which("npm.cmd")
    if not node_bin or not npm_bin:
        raise SystemExit(
            "未检测到 Node.js / npm。请前往 https://nodejs.org/ 安装 Node.js 24 LTS 后重试。"
        )
    node_ver = subprocess.check_output([node_bin, "--version"], text=True).strip()
    major, minor = map(int, node_ver.lstrip("v").split(".")[:2])
    if not (major == 20 and minor >= 19 or major == 22 and minor >= 12 or major > 22):
        raise SystemExit(f"Node.js {node_ver} 不兼容，请安装 Node.js 24 LTS 后重试。")
    print(f"    Python: {sys.version.split()[0]} (64-bit) | Node: {node_ver}", flush=True)

    # 检查项目目录可写性
    probe = ROOT / ".visionsoul_write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise SystemExit(f"项目目录不可写：{ROOT} ({exc})") from exc
    return node_bin, npm_bin


def ensure_venv() -> None:
    if VENV_PY.is_file():
        run_step("核对已有虚拟环境版本", [str(VENV_PY), "-c",
                 "import sys; sys.exit(sys.version_info[:2]!=(3,13) or sys.maxsize<2**32)"])
        print("\n==> 2/6 复用已有虚拟环境 .venv", flush=True)
        return
    run_step("2/6 创建项目虚拟环境 .venv", [sys.executable, "-m", "venv", str(VENV_DIR)])


def install_backend_deps() -> None:
    run_step(
        "3/6 安装后端与沙箱锁定依赖",
        [
            str(VENV_PY), "-m", "pip", "install",
            "-r", str(ROOT / "backend" / "requirements.txt"),
            "-r", str(ROOT / "backend" / "requirements-sandbox.txt"),
        ],
    )


def build_frontend(npm_bin: str) -> None:
    run_step("4/6 安装前端依赖 (npm ci)", [npm_bin, "--prefix", str(ROOT / "frontend"), "ci"])
    run_step("4/6 构建前端静态资源", [npm_bin, "--prefix", str(ROOT / "frontend"), "run", "build"])
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("前端构建完成后未找到 frontend/dist/index.html。")


def install_sandboxes() -> None:
    print("\n==> 5/6 安装并校验双语言 WASI 沙箱运行时", flush=True)
    if PY_WASM.is_file():
        print(f"    Python WASI 运行时已存在，跳过重复下载：{PY_WASM}", flush=True)
    else:
        run_step("安装 Python WASI 运行时", [str(VENV_PY), str(ROOT / "tools" / "install_python_sandbox.py")])
    if C_BUNDLE.is_file():
        print(f"    C (YoWASP Clang) 运行时已存在，跳过重复下载：{C_BUNDLE}", flush=True)
    else:
        run_step("安装 C (YoWASP Clang) 运行时", [str(VENV_PY), str(ROOT / "tools" / "install_c_sandbox.py")])


def ensure_env_file() -> None:
    print("\n==> 6/6 检查本机脱敏配置文件 backend/.env", flush=True)
    if ENV_FILE.is_file():
        print("    已存在 backend/.env，保留现有配置不覆盖。", flush=True)
        return
    if not ENV_EXAMPLE.is_file():
        raise SystemExit("缺少 backend/.env.example 模板文件。")
    content = ENV_EXAMPLE.read_text(encoding="utf-8")
    # 首次安装默认关闭本地语音权重加载，确保无语音权重也能直接演示纯画面样例
    content = content.replace("AUDIO_ENABLED=true", "AUDIO_ENABLED=false", 1)
    ENV_FILE.write_text(content, encoding="utf-8")
    print("    已从模板生成 backend/.env（不含密钥，默认 AUDIO_ENABLED=false）。", flush=True)


def main() -> None:
    _, npm_bin = check_environment()
    ensure_venv()
    install_backend_deps()
    build_frontend(npm_bin)
    install_sandboxes()
    ensure_env_file()
    print("\n全部安装步骤已完成！", flush=True)


if __name__ == "__main__":
    main()
