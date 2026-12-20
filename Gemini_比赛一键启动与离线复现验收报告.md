# VisionSoul 比赛一键启动与离线复现验收报告

- **验收日期**：2026-12-20
- **基线提交**：`f08ba7277eaf4a00f24e504dc45808d36bd0f101`（本地 `master`）
- **独立分支**：`gemini/competition-repro`
- **独立工作树**：`G:\VisionSoul-worktrees\competition-repro`
- **原目录保护**：`G:\VisionSoul` 未做任何修改；正式错题库 `G:\VisionSoul\backend\storage\mistakes.sqlite3` 前后 SHA-256 均为 `492e49984bdde4232d84567ddc1e1565100de255175fb8cddab7df8f525e1c23`（零污染）。

---

## 一、第一阶段：依赖与启动审计摘要

| 组件/文件 | 依赖与版本 | 来源 | 是否必需 | 缺失影响 | 本轮处理办法 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| Python 运行时 | 64 位 Python 3.13（含 Tcl/Tk） | python.org | 必需 | 无法创建 `.venv` 或运行后端 | `首次安装.cmd` 优先检测 `py -3.13` / `python` / `D:\Python`，缺失时给官方下载指引 |
| Node.js / npm | Node.js 24 LTS | nodejs.org | 必需 | 无法构建前端及运行 YoWASP Clang | `setup_visionsoul.py` 校验 `node`/`npm.cmd`，缺失时给官方下载指引 |
| 后端与沙箱锁定依赖 | `requirements.txt` + `requirements-sandbox.txt`（41 包，含 `fastapi==0.115.6`、`av==19.0.2`、`wasmtime==50.0.1`、`faster-whisper==1.2.1`） | PyPI | 必需 | 后端或 WASI 沙箱无法启动 | 保留完整锁定文件，在项目 `.venv` 内安装 |
| 前端静态资源 | React 19 + Vite 8 (`frontend/package-lock.json`) | npm | 必需 | `/app/` 返回 404 | `setup_visionsoul.py` 自动执行 `npm ci` + `npm run build` |
| Python / C WASI 运行时 | CPython WASI `3.13.17` / YoWASP Clang `22.0.0-git20542-10` | GitHub Releases / npm Registry | 必需 | 对应语言沙箱无法运行 | 复用原 SHA-256 校验安装器，并在 `setup_visionsoul.py` 中增加已存在跳过逻辑，解决旧 Python 安装器重复执行报错问题 |
| `backend/.env` 与语音权重 | DeepSeek API Key / faster-whisper-small (~480MB) | 用户自配 / HuggingFace | 可选 | 无密钥无法在线调用；无权重无法转写音频 | 首次安装从 `.env.example` 生成无密钥配置并默认 `AUDIO_ENABLED=false`；离线演示无需密钥与语音权重 |
| 本地 IDE (VS / PyCharm) | Visual Studio / PyCharm | 本机可选 | 可选 | 无法自动拉起外部 IDE | 已实测无 VS 时自动保存源码并在浏览器/桌面窗口展示结果 |

---

## 二、修改与新增文件清单

### 新增文件
- `首次安装.cmd`、`tools/setup_visionsoul.py`：一键环境检测、虚拟环境创建、依赖安装、前端构建、双 WASI 沙箱幂等安装与脱敏 `.env` 生成。
- `离线演示.cmd`、`tools/start_demo_workbench.py`：显式离线演示入口（端口 `18766`，隔离存储 `backend/storage/demo/`，`MISTAKE_PROFILE=test`，端口占用不强杀进程）。
- `tools/build_demo_samples.py`：公开演示素材与内容哈希清单生成器。
- `demo_samples/c_video_sum.mp4`、`demo_samples/python_fill_5_2.png`、`demo_samples/manifest.json`：原创无隐私演示素材与预存模拟响应（按内容 SHA-256 绑定）。
- `tests/test_offline_demo.py`：离线演示端到端专项测试。
- `prompts/P244_比赛一键启动与离线复现专项.md`、`Gemini_比赛一键启动与离线复现验收报告.md`。

### 修改文件
- `backend/app/core/config.py`：新增默认关闭的配置项 `offline_demo_manifest: Path | None = None`。
- `backend/app/services/deepseek.py`：仅当显式配置 `offline_demo_manifest` 时按图片/帧字节 SHA-256 精确匹配预存模拟响应（0 外网调用，未匹配返回 422）；日常在线模式零影响。
- `README.md`：更新首屏一键安装/启动说明与一页评委复现清单。

---

## 三、实测验证证据

| 测试项 | 执行命令 / 方式 | 结果 | 关键证据 |
| :--- | :--- | :---: | :--- |
| 首次安装（同机干净工作树） | `cmd.exe /c 首次安装.cmd` | **PASS (0)** | 创建 `.venv`，安装 41 个依赖，前端构建 202ms，双 WASI 沙箱下载并 SHA-256 校验通过，生成无密钥 `.env` |
| 重复安装幂等性 | 再次运行 `cmd.exe /c 首次安装.cmd` | **PASS (0)** | 复用 `.venv`，跳过已校验双 WASI 运行时不重复下载，保留已有 `.env` 不覆盖 |
| 前端单元测试与构建 | `npm.cmd --prefix frontend test` / `run build` | **PASS (0)** | **85/85 PASS**，构建耗时 187ms |
| 离线端到端专项测试 | `unittest -v test_offline_demo`（真实 `127.0.0.1` 服务） | **PASS (0)** | **4/4 PASS**：`/health` & `/app/` 200；C 视频做题 WASI 双样例过 + 新输入手动试跑输出 `偶数和: 18`；Python 五空错两空精准定位 `[2, 4]`（0 误判）并写入隔离测试库；陌生图片返回 422 拒绝 |
| 后端核心回归套件 | `unittest test_workspace test_video_chat test_c_sandbox test_python_sandbox test_mistake_memory test_offline_demo` | **PASS (0)** | **70/70 PASS**（96.05s） |
| 代码格式检查 | `git diff --check` | **PASS (0)** | 无尾随空白或冲突标记 |
| 正式库隔离核查 | 对比 `G:\VisionSoul\backend\storage\mistakes.sqlite3` SHA-256 | **PASS** | 测试前后哈希完全一致，零污染 |

---

## 四、离线回放边界与遗留问题

- **回放边界**：仅在显式通过 `离线演示.cmd`（设置 `OFFLINE_DEMO_MANIFEST`）启动时生效，使用人工构造的模拟响应，所有模型回复均明确标注「【离线演示·预存模拟响应，WASI 沙箱实时编译运行】」；上传、抽帧、骨架还原、WASI 编译运行、逐空归因、手动试跑与错题库收录全部为实时真实执行。在线模式请求失败绝不会自动切到演示结果。
- **未验证项与遗留说明**：
  1. 本轮为**同机干净独立工作树验证**（复用了本机已安装的 Python 3.13.7、Node.js v24.21.0 及系统 pip/npm 缓存），尚未在全新异机 Windows 电脑上实测。
  2. 首次安装阶段仍需联网下载 PyPI/npm 依赖及两个 WASI 运行时；安装完成后离线演示阶段可完全断网、无 API Key 运行。

---

## 五、Codex 复查命令与回退办法

```powershell
Set-Location G:\VisionSoul-worktrees\competition-repro
git status --short
git diff --check
G:\Nodejs\npm.cmd --prefix frontend test
$env:PYTHONPATH = 'backend;tests;.'
$env:MISTAKE_PROFILE = 'test'
.\.venv\Scripts\python.exe -B -X utf8 -m unittest test_workspace test_video_chat test_c_sandbox test_python_sandbox test_mistake_memory test_offline_demo
```

- **回退办法**：所有改动均隔离在独立工作树 `G:\VisionSoul-worktrees\competition-repro`（分支 `gemini/competition-repro`），原项目 `G:\VisionSoul`（`master` = `f08ba72`）未受任何影响；如需放弃，直接移除该工作树与分支即可。
