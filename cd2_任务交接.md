# VisionSoul 项目交接给 Gemini

更新日期：2026-12-12。项目根目录：`G:\VisionSoul`。本文件替代旧版交接状态；接手前请先读本文件、`AGENTS.md`、`GEMINI.md` 和 `开发便签.md`，再核对 `git status -sb` 与当前源码。项目规则以根目录当前 `AGENTS.md` 为准。

## 项目目标

VisionSoul 是面向编程学习的 Windows 本机工作台。用户可以通过文字、照片或短视频提交题目，在网页工作台中生成 Python/C 代码并自动进行 WASI 编译运行；桌面端并排查看源码和结果，支持手动试跑、完整题讲解和填空错题讲解。

核心约束：开发必须延续现有实现；图片、视频工作先查现有代码、配置、`prompts/`、Git 和测试，优先复用既有识读、按需高清、缓存与沙箱流程。保护用户未提交数据。未经明确授权不推送 Git。不得自动使用 GPT 充值卡；GPT 额度耗尽即停工，不得由 Gemini 额度接管写代码或跑测试。

## 当前 Git 与工作区

- 当前分支 `master`，HEAD：`bbd5aba Restore low-detail photo explanations with bounded high-detail review`。
- 上一项主要提交 `53f3399` 完成图片识读增强、纯逻辑多空归因和三类题桌面验收；`bbd5aba` 在其基础上恢复讲解图片低细节优先及一次按需高清复核。
- 最近核对的 Git 状态中只有两个原有无关未跟踪项：`is and companion conversations` 与 `材料提交/`。不要将它们加入提交或擅自清理。接手时重新检查状态，勿假设状态未变化。
- 当前没有已知的已授权后台 Codex 作业。Antigravity 与本机 Codex CLI 的后台派单流程见 `GEMINI.md`；开始派发前确认当前环境实际提供的 runner 和额度，不能因为旧交接记录写过 CLI 可用就假定仍可用。

## 已完成能力与最近几轮对话

1. **图片讲解及填空骨架自检（P129）**：上传照片后在讲解模式下读取题面、空位与作答，保留原答和修正版的分步 WASI 证据。展示中的实际输出、退出码、错空编号以结构化沙箱记录为准。对骨架编号、行记录、参考片段还原进行核对，局部存疑应只标相关空位。
2. **识图、逻辑归因及三类桌面验收（P130，提交 `53f3399`）**：增加讲解题图预处理、多栏阅读提示及锚点局部核对；纯逻辑多空按单空恢复用例、组合验证、不可唯一归因区分。预算仍最多五次运行。填错填空、空白填空、普通完整题三类均检查「AI 自测」「手动试跑」「整题讲解」「错题讲解」四页签及手动输入。验收后，网页顶部独立填空入口被收进讲解页的折叠本机复验区，直接粘贴模板仍为 0 次模型调用。
3. **图片精度策略回接原项目（P131，提交 `bbd5aba`）**：上一轮曾令讲解图片首次请求直接使用 `high`，用户指出应沿用已有低细节优先策略。本轮改成默认 `DEEPSEEK_IMAGE_DETAIL`（当前本机配置为 `low`）；识读发现题面关键位置不清、骨架无法核对或填空局部存疑时，合用现有一次交付重试做一次 `high` 复核。复核后仍存疑则提示具体位置，不无限重试。原答沙箱证据与代码生成、修正版验证链路继续运行。清晰照片只发低细节请求；模糊照片可能增加一次模型调用和图像用量。
4. **新加长期协作约定**：用户明确要求所有图片/视频相关工作衔接已有项目基础，已记入 `AGENTS.md` 及用户长期便签。不要另建平行工作流，也不要无说明覆盖既有策略。

详细实现、测试结果和限制分别见：

- `prompts/P129_图片填空转写自检与实测事实对齐.md`
- `prompts/P130_图片识读与逻辑归因及三类题验收.md`
- `prompts/P131_讲解图片低细节优先与按需高清复核.md`
- `开发便签.md` 的图片识别、界面与工程分组

## 代码入口

| 路径 | 用途 |
| --- | --- |
| `frontend/src/main.jsx` | 做题工作台与讲解模式入口；讲解内含折叠的本机模板复验区。 |
| `frontend/src/MediaWorkspace.jsx`、`MediaChatPanel.jsx`、`chat-workflow.mjs` | 图片/视频选择、素材上传、对话提交及话题状态。 |
| `frontend/src/FillAnalysisPanel.jsx`、`WrongReview.jsx`、`fill-analysis.css` | 直接粘贴填空模板、本机验证结果和逐空错题卡片。 |
| `backend/app/services/chat.py` | 做题/讲解主链路、图片首轮低细节与按需高清复核，以及源码、原答和修正版交付。 |
| `backend/app/services/deepseek.py`、`images.py` | DeepSeek 请求、图片精度配置和讲解高清读取视图。 |
| `backend/app/services/photo_fill.py` | 照片填空结构解析、空号/锚点完整性自检、局部存疑标记。 |
| `backend/app/services/fill_analysis.py`、`fill_presentation.py` | WASI 原答/逐空/有限组合验证、证据归因与网页结构化展示。 |
| `backend/app/services/python_result_window.py` | 桌面沙箱四页签、默认页签、复制和手动试跑。 |
| `backend/app/services/c_sandbox.py`、`python_sandbox.py` | C 与 Python 的 WASI 编译运行及输出校验。 |
| `backend/app/services/videos.py`、`video_reading.py`、`video_extract.py`、`video_selection.py` | 视频采样、关键画面选择、长视频按需局部高清复核。 |
| `backend/app/core/config.py`、`backend/.env.example` | 应用配置定义与安全示例；密钥仅留在本机 `backend/.env`，严禁输出或提交。 |
| `tests/`、`frontend/src/*.test.mjs` | 后端和前端回归测试。 |

## 技术栈与运行约定

- Windows / PowerShell；后端 FastAPI、Pydantic、SQLite；前端 React、Vite；桌面结果窗口 Tk。
- 本机 Python 虚拟环境 `.venv`；C 使用 WASI 编译器与 Wasmtime，Python 使用 Python WASI。实际版本和路径接手时重新检查。
- 开发预览地址通常为 `http://127.0.0.1:8765/app/`，健康检查 `/health`。检查占用端口和现存进程后再启动，避免误杀或重复启动。
- 完整题做题/讲解使用 `POST /api/chat/messages`，模式分别为 `space=work` 与 `space=explain`；填空逐空使用 `POST /api/fill-analysis/run`；桌面手动试跑使用已有 sandbox-runs 接口。
- 模板本机验证不请求模型。上传素材不自动调用模型；显式提交才分析。聊天请求重放须命中缓存，不重复付费调用。
- 图片：默认精度是配置值，当前本机 `.env` 为 `low`；讲解发现可定位的图像证据缺项时最多补一次 `high`。高细节增加单次图像用量的可能性应向用户如实说明。
- 视频：沿用已有长短视频时长分界、采样与按需局部高清策略，不把静态照片逻辑机械替换视频策略。查看 `P093`、`P099`、`P019`、`P031` 等记录及 `videos.py`。
- 识图不确定时标具体空位/画面区域；有限组合验证未覆盖的情况显示候选或未验证，不能把推测写成确定结论。聊天文字、桌面解释与真实运行数据必须一致。

## 当前待办

按优先级推进，先做只读摸底再由用户当前任务决定是否改代码：

1. **重点抽查真实照片识读**：真实手写、重度模糊、倾斜、多栏和跨栏代码。现有演示只覆盖双栏、轻度模糊及模拟手写字体，不能宣称真实手写准确率已通过。记录能识稳的部分和存疑位置，不为达成通过率而猜测。
2. **抽查纯逻辑多空候选边界**：五次沙箱预算内，核对不同错误组合是否保守标为「已定位单空」「组合候选」或「无法唯一归因」。没有可信参考或没有运行的空位保持未验证。
3. **视频主线按开发便签继续**：视频识别红字目标为不同滚动速度实拍题面，检查局部补帧是否覆盖输入、排序与输出规则。先检查现有自动高清、采样和缓存实现，再设计最小补强。
4. **复杂题多轮改码回归**：对照开发便签中对话与记忆目标，选择既有错误案例，核对新约束更新、自测预期刷新、TXT 文件与屏幕输出。

这些项目尚未在本轮执行；交接文档只列当前方向，不代表待办已开始。

## 测试证据与限制

P131 记录的专项回归为后端 216 项（对话相关 63、填空 15、图片上传 11、源码交付 9、视频相关 118），前端 81 项通过；使用模拟模型，不代表真实 API 模糊图片评估。P130 记录三类题的桌面实测和手动 WASI 输入。接手后任何新改动须按实际变更跑相关测试，报告准确的范围与结果，不要把专项通过写成全项目全量通过。

## Windows 启动参考

启动前先核对工作区状态、端口、Python/Node 位置和现有服务。常见构建/服务命令：

```powershell
Set-Location 'G:\VisionSoul'
npm.cmd --prefix .\frontend run build
Set-Location .\backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

测试只在明确要求验证或代码改动需要验收时运行，并按 `AGENTS.md`/`GEMINI.md` 的后台派发要求执行。禁止自动使用 GPT 充值卡；GPT 额度不足立即停止，不能改用 Gemini 额度继续执行。
