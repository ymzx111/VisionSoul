# VisionSoul · cd2 任务交接

交接日期 **2026-12-06**。项目根目录 **`G:\VisionSoul`**。进入目录后先读本文件、[AGENTS.md](AGENTS.md) 和 [开发便签.md](开发便签.md)，再用 `git status -sb` 核对现场。Antigravity 的调度要求见 [GEMINI.md](GEMINI.md)。

## 1. 项目目标与当前进度

VisionSoul 是面向编程学习的 Windows 本机工作台。用户可用文字、题面照片或短视频输入题目，生成 Python 或 C 源码后，用本机 WASI 沙箱验证，再在编辑器里对照代码、运行结果和讲解。

| 已完成模块 | 当前行为 |
| --- | --- |
| 图片与视频读题 | 图片及短视频读题、按需高清补帧、可选本地对白转写。模型调用由明确的分析或转录动作触发。 |
| 做题工作台 | 默认入口。生成完整源码，自动运行可用的自测用例，支持标准输入以及授权单个本机文件进行补跑。 |
| 讲解模式 | 独立话题、草稿和历史。完整题同轮交付带中文注释的源码和四部分讲解，复用普通做题的 WASI 验证与桌面交付。输出仍留在网页聊天，桌面跑通后默认选中「代码讲解」。 |
| 填空／错题解析 | 支持 C 和 Python 编号模板。保留并运行原作答，使用可选可信参考做单空对照。报告保留实际／预期和编译错误，证据不足时列候选，命中本地错题经验时标出编号。贴模板直接验证消耗 0 次模型调用。 |
| 桌面沙箱窗口 | 「AI 自测」「手动试跑」「代码讲解」「错题讲解」可切换。填空提交默认跳到「错题讲解」，同时能看整题逻辑。普通完整题的「错题讲解」显示空状态。两个讲解页可滚动、复制。 |
| 话题与历史经验 | SQLite 保存本机话题。工作、讲解、角色空间隔离。编程经验库本地检索。角色功能暂停迭代，当前主线是编程工作台。 |

**cd2 已交付的重点**见 [开发便签 P115–P120](开发便签.md#界面与工程)。P116–P117 核对并修复了两类交付问题：回答漏掉完整源码时按原规则补全，以及沙箱已有运行结果但讲解分支此前跳过了桌面交付。P118–P119 加入可复制的整题讲解和四板块细化。P120 加入独立的错题讲解和逐空证据展示。

**已有验收证据**见 [P117](prompts/P117_讲解模式桌面沙箱交付.md)、[P119](prompts/P119_代码讲解四部分精讲.md) 和 [P120](prompts/P120_桌面错题讲解页签.md)。P120 五空 C 题用 `p + *i` 与 `i < 4` 模拟两处错误。输入 `1 2 3 4 5`，原答编译失败，只改指针后得到 `10`，再改循环上界后得到预期 `15`。桌面自动打开第 4 页并展示四段分析。该轮记录有 79 项前端测试、80 项后端相关测试、前端构建和 Tk 页签检查通过。

**Git 基线与当前待办**。交接时本地 `master` 的 HEAD 为 `9e4a4ea`，较本机 `origin/master` 跟踪引用领先 9 个提交。`16510e8` 已收录 P116–P120，`9e4a4ea` 收录历史错题档案。本轮接入文件单独留在工作区。旧版 `docs/项目交接.md`、`材料提交/` 和已有杂项为交接前留存。当前待验证的是 Antigravity 后台派单和新签出目录的演示复现。

## 2. 当前项目目录与核心文件说明

下表路径均相对于项目根目录。

| 路径 | 职责 |
| --- | --- |
| `frontend/src/main.jsx`、`MediaWorkspace.jsx` | 工作台入口及三种模式切换，素材选择和上传。 |
| `frontend/src/MediaChatPanel.jsx`、`chat-workflow.mjs` | 文字／媒体对话、各空间话题状态、源码与运行结果展示。 |
| `frontend/src/FillAnalysisPanel.jsx` | 编号模板、原作答、参考片段与用例表单，提交本地验证并展示证据。 |
| `backend/app/main.py`、`backend/app/api/routes/workspace.py` | FastAPI 应用、路由与 `/app/` 前端页面。 |
| `backend/app/api/routes/chat.py`、`backend/app/services/chat.py`、`chat_store.py` | 做题与讲解请求、模型和沙箱交付、SQLite 话题存取。 |
| `backend/app/prompts/code_explanation.md`、`fill_template.md` | 完整题四板块讲解和媒体题面转录的提示词。 |
| `backend/app/api/routes/fill_analysis.py`、`backend/app/services/fill_analysis.py`、`fill_review.py` | 填空入口、WASI 逐空验证、错题四板块与整题说明。 |
| `backend/app/services/local_ide.py`、`python_result_window.py` | 保存源码、交付编辑器、显示 Tk 沙箱窗口及四个页签。 |
| `backend/app/services/python_sandbox.py`、`c_sandbox.py`、`sandbox_file_access.py` | 两种语言的沙箱、独立预期比较、文件授权。 |
| `backend/app/services/videos.py`、`video_extract.py`、`vision.py`、`deepseek.py` | 视频采样、图片理解、云端模型接入。 |
| `backend/app/core/config.py`、`backend/.env.example`、`backend/requirements*.txt`、`frontend/package*.json` | 配置默认值、环境变量模板与依赖入口。实际密钥位于本机 `backend/.env`。 |
| `backend/app/data/task_experiences.json`、`docs/error_cases/` | 本地经验检索条目与可复现错题档案。 |
| `tests/`、`frontend/src/*.test.mjs`、`tools/` | 回归测试、沙箱安装和演示工具。 |

## 3. 技术栈与环境约束

- **本机环境。** Windows + PowerShell。本次核对到项目虚拟环境 Python 3.13.7、Node.js 24.21.0、npm 11.19.0。前端用 React／Vite，后端用 FastAPI／Pydantic／Uvicorn，存储用 SQLite，桌面结果用 Tk。C 工具链使用 WebAssembly 编译器与 Wasmtime，Python 使用 Python WASI。视频用 PyAV，可选本机 faster-whisper。DeepSeek、Whisper 和沙箱工具链是第三方组件，来源见 [第三方模型与数据使用说明](docs/第三方模型与数据使用说明.md)。
- **本机运行。** 已检查到 `frontend/dist/index.html`、本机配置文件以及两套启用的 WASI 运行时。交接时 `8765` 未监听。先查看 [Windows 复现指南](README.md#10-分钟复现指南windows)，缺依赖时按文档安装。C 自动打开 Visual Studio 取决于 `LOCAL_VISUAL_STUDIO` 配置，Python 有 IDLE 等现有交付路径。
- **接口约定。** 完整做题和讲解使用 `POST /api/chat/messages`，分别使用 `space=work`、`space=explain`。已有结果补跑走 `POST /api/chat/sandbox-runs`。填空用 `POST /api/fill-analysis/run`，媒体转录是独立的 `POST /api/fill-analysis/template`。本机交付、填空和补跑有环回及同源检查，应从 `http://127.0.0.1:8765/app/` 发起。填空模板支持 C 的 `/*[1]*/` 或 Python 的 `___1___`。
- **易踩问题。** 讲解任务应分别确认源码、沙箱和桌面显示，浏览器已有输出时仍可核对桌面交付分支。模型自测和独立预期要分别核对。编译失败时依然需要保存原作答并展示诊断。DeepSeek 顶部「已配置」只表示本机填了密钥字段。遇到无法连接先检查 `/health`、实际服务进程和网络环境，再用最小授权样例核对模型连通性。
- **数据与 Git。** 保护现有 Git 历史和用户改动。密钥、SQLite、运行时、权重、生成源码和本机素材保留在本地。每个实际项目改动按 [AGENTS.md](AGENTS.md) 更新开发便签和对应 P 记录。用户负责提交，未经确认禁止推送。

从 PowerShell 启动本机工作台：

```powershell
Set-Location 'G:\VisionSoul'
npm.cmd --prefix .\frontend run build
Set-Location .\backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

启动后访问 [健康检查](http://127.0.0.1:8765/health) 和 [工作台](http://127.0.0.1:8765/app/)。以下回归命令从仓库根目录执行，可作为 Antigravity 派给本地 Codex 的验收命令：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_fill_analysis.py' -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_chat*.py' -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_*sandbox.py' -v
npm.cmd --prefix .\frontend test
npm.cmd --prefix .\frontend run build
```

## 4. 下一步待办任务清单（按优先级排序）

1. **P0 · 接通 Antigravity → 本地 Codex CLI。** 在 Antigravity 中打开 `G:\VisionSoul`，确认其能读取 `GEMINI.md`，并通过当前环境提供的 `background` 或 `codex-runner.mjs` 启动本机 `codex`。本机已能执行 `codex --version`（`0.167.0-alpha.3.2`）和 `codex exec --help`，帮助确认支持 `-C`、`--sandbox` 和 `--json`。仓库内未找到 `codex-runner.mjs`，外部运行器、CLI 鉴权及 Job ID 回传有待实测。先派一个只读任务，要求读取本文件和 `AGENTS.md`，回报仓库根目录及 HEAD。**验收**：前台立即收到运行器的 Job ID，同一编号可查状态和最终结果，返回正确工作目录和提交，Git 工作区状态保持一致。如果派发入口缺失，先解决运行器接入，再派开发任务。

   交给 Antigravity 的首条任务可直接使用：**「读取根目录的 GEMINI.md、cd2_任务交接.md 和 AGENTS.md。按 P0 提交一个后台只读 Codex 作业，立即返回 Job ID。作业核对 `git rev-parse --show-toplevel`、`git rev-parse --short HEAD` 和 `git status -sb`，完成后回报结果。」**

2. **P1 · 在新签出目录验收三种工作台模式和素材授权。** 以当前本地提交为基线复现 [README 演示](README.md#4-验收照片和视频两条流程)。先用测试和合成样例跑通，再按需要做真实模型联调。**验收**：普通模式可生成、自动验收和补跑。完整题讲解具备中文注释与四部分讲解，切换模式后草稿和历史独立。五空错答能够复现原答编译失败、只改一空输出 `10`、两处修正输出 `15`，默认打开「错题讲解」，四页签可切换，讲解可复制。文件题只读取本轮选中的测试文件，取消授权后保持未授权状态。

3. **P2 · 按实测问题修复复杂题多轮改码。** 从 [错题索引](docs/error_cases/README.md) 选取输入方式、分隔符、排序或 TXT 输出变化的案例。用同一份独立期望比对各轮结果，把发现的问题交给 Codex 做最小修复。**验收**：改动后的输入和输出约束进入后续轮次，原本仍适用的边界规则保留，TXT 结果和屏幕输出均符合题意，有针对性的回归证据。

4. **P3 · 补齐多图和低清视频读题的复核。** 分别用合成或已授权样例核对多图题干、表格、样例合并，以及长视频局部补帧和对白对规则的补充。**验收**：指出判定依据来自哪张图、哪段画面或转写，样例能复现输入、排序和输出规则。材料模糊或规则冲突时明确追问。
