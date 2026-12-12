# VisionSoul 项目交接（Gemini 独立推进）

更新日期：2026-12-12。项目根目录：`G:\VisionSoul`。接手新会话前请优先读取本文件、`AGENTS.md`、`GEMINI.md`、`.antigravityrules` 与 `开发便签.md`，再核对 `git status -sb`。

## 项目目标与核心约束

VisionSoul 是面向编程学习的 Windows 本机工作台（React/Vite + FastAPI + SQLite + Tk 桌面窗 + Python/C WASI 沙箱），支持文字、照片与短视频读题、生成并验证 Python/C 源码，以及桌面端四页签（AI 自测 / 手动试跑 / 整题讲解 / 错题讲解）对照查看。

- **执行方式**：由 Antigravity 独立使用 Gemini 模型直接推进开发、修改与测试，不再依赖 GPT/Codex 额度。
- **边界与规则**：所有读写与业务命令锁定在 `G:\VisionSoul` 内部（仅授权调用 `D:\Python` 与 `G:\Nodejs` 作为运行时解释器）；沟通禁止“您”与客套话，汇报附大白话总结；多文件/核心重构先列计划待确认；Git 仅在阶段性节点询问，确认后做中文 commit message 本地提交，默认不 `push`。
- **复用策略**：延续现有低细节优先 + 最多一次按需高清复核（静态图片）、12 秒长短片分界与局部复核（视频）、0 次模型调用的本机模板复验及缓存重放链路。

## 当前 Git 与工作区状态

- **分支与 HEAD**：`master`，当前 `HEAD` 为 `0b02655 修复桌面沙箱窗可见性与图片填空骨架解析兼容`（领先 `origin/master` 16 个提交）。
- **本轮已提交里程碑**：
  - `925b696`（P132）：多空逻辑归因 5 次沙箱预算边界补强与压测；用户核对文件样例零调用自动采纳；工作模式缺源码精简重试与首答完整遇重试截断保留首答。
  - `6075ba0`（P133）：12 秒内短片显式重点区间 0.5 秒原片局部补抽；长片跨 5 秒要求/输出区 4 帧总预算内双段复核；多图合题稳定图号与原始题干首图防挤出；可信对白规则带段号与时间戳绑定题意清单，校对白后自动失效旧依据。
  - `63a524e`：更新 `.antigravityrules` 与交接文档基线。
  - `0b02655`：修复 `local_ide.py` 桌面沙箱窗 `STARTUPINFO` 可见性；修复 `photo_fill.py` 与 `chat.py` 对多行 JSON、冒号、```` ```json ```` 围栏、大写语言名、省略 `uncertain`、数字值及常见题图空位写法（`/* (1) */`、`_____(1)_____`、`(1)____` 等）的兼容，高清复核保留首轮可靠骨架并新增终端失败预览日志。
- **未跟踪项（保持原样，勿提交勿清理）**：`is and companion conversations`、`材料提交/`。
- **环境与启动注意**：桌面快捷方式指向 `http://127.0.0.1:8000/app/`（仅开浏览器，不自动启后端）。**后端须在本机桌面 PowerShell（或 PyCharm 终端）中启动**，否则受 Antigravity 后台 UI 隔离限制会导致 Visual Studio 与 Tk 沙箱窗隐藏在后台：
  ```powershell
  Set-Location 'G:\VisionSoul\backend'
  ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```

## 早期已完成能力摘要（P129–P131）

- **P129–P130（`c918e68`、`53f3399`）**：图片讲解填空骨架自检、纯逻辑多空归因（5 次预算内区分单空/组合候选/无法唯一归因）、三类题桌面四页签验收，独立填空入口收进讲解页折叠本机复验区（0 次模型调用）。
- **P131（`bbd5aba`）**：恢复讲解图片默认低细节优先（`DEEPSEEK_IMAGE_DETAIL=low`），仅存疑时复用一次重试做 `high` 复核。

详细记录见 `prompts/P129`–`prompts/P133` 与 `开发便签.md`。

## 核心代码入口

| 路径 | 职责 |
| --- | --- |
| `frontend/src/main.jsx`、`MediaWorkspace.jsx`、`MediaChatPanel.jsx`、`FillAnalysisPanel.jsx` | 做题/讲解模式入口、素材上传对话及折叠本机模板复验。 |
| `backend/app/services/chat.py`、`sample_review.py` | 主对话与讲解链路、多图编号防挤出、用户文件样例零调用采纳、截断重试保护与高清复核。 |
| `backend/app/services/photo_fill.py`、`fill_analysis.py`、`fill_presentation.py` | 图片填空骨架提取与占位符规范化、WASI 5 次预算逐空/组合归因与复盘卡片。 |
| `backend/app/services/local_ide.py`、`python_result_window.py` | 源码保存、Visual Studio / IDLE 打开与 Tk 桌面四页签窗口。 |
| `backend/app/services/videos.py`、`video_reading.py`、`video_focus.py`、`audio_evidence.py` | 短片显式重点区间 0.5 秒补抽、长片跨 5 秒双段复核、对白规则时间戳绑定与校对失效。 |

## 已验证测试基线

- **全仓库扫雷（`6075ba0` 基线）**：后端 `tests/` 全量 **360/360 通过**，前端 `npm test` **81/81 通过**，Vite 生产构建通过（合计 **441/441 全绿**）。
- **最新提交（`0b02655`）专项复验**：`test_extract_photo_fill_accepts_colon_multiline_json_uppercase_lang_and_omitted_uncertain` **1/1 通过**，`test_chat_spaces.py` **34/34 通过**，`test_c_five_blank_demo_three_right_two_wrong_locates_both_logic_errors` **1/1 通过**（真实 C WASI 4 轮试跑，0 次模型调用）。

## 下一步优先待办

1. **验证最新 `photo_fill` 修复在真实题图上的表现**：在本机 PowerShell 重启 `uvicorn`（端口 `8000`）后重新上传 5 空 C 题图，确认右侧「错题讲解」正常展示逐空分析；若仍有解析失败，直接查看终端 `图片填空解析失败 reason=... preview=...` 日志做最终微调。
2. **真实照片与滚动视频真机抽查**：抽查真实手写、重度模糊、倾斜、多栏题图，以及真实快/慢滚动录屏与口述规则视频的实际 API 表现。
3. **复杂题真实 API 多轮改码抽查**：按需使用真实复杂题核对自测预期刷新与 TXT/屏幕输出一致性。
