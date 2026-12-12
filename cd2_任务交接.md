# VisionSoul 项目交接（Gemini 独立推进）

更新日期：2026-12-13。项目根目录：`G:\VisionSoul`。接手新会话前请优先读取本文件、`AGENTS.md`、`GEMINI.md`、`.antigravityrules` 与 `开发便签.md`，再核对 `git status -sb`。

## 项目目标与核心约束

VisionSoul 是面向编程学习的 Windows 本机工作台（React/Vite + FastAPI + SQLite + Tk 桌面窗 + Python/C WASI 沙箱），支持文字、照片与短视频读题、生成并验证 Python/C 源码，以及桌面端四页签（AI 自测 / 手动试跑 / 整题讲解 / 错题讲解）对照查看。

- **执行方式**：支持 Antigravity（Gemini）独立推进，或在用户要求时调度本机 Codex CLI（`v0.177.1`，路径 `C:\Users\lwddj\AppData\Local\OpenAI\Codex\bin\0c5c13f43ecf19fd\codex.exe`，默认 `gpt-6.3-astra` / `medium`，禁止擅自升档或触发重置卡/付费）。
- **边界与规则**：所有读写与业务命令锁定在 `G:\VisionSoul` 内部（仅授权调用 `D:\Python` 与 `G:\Nodejs` 作为运行时解释器）；沟通禁止“您”与客套话，汇报附大白话总结；前台可视化运行，禁止静默黑盒；Git 仅在阶段性节点询问，确认后做中文 commit message 本地提交，默认不 `push`。
- **图片填空核心原则（12.13 确立：放宽门槛、宽进严测、优先出结果）**：
  - 最终目标为全自动链路：**错题图 -> 自动解析 -> 左侧 VS 打开正确代码 + 右侧沙箱窗展示极简错题卡片与清晰整题讲解**。
  - **不再**用过严的静态格式/骨架门禁一刀切阻断沙箱试跑：放行修正版常见安全改写（`gets` -> `fgets`、`scanf` 返回值检查、比较分支调序）、兼容多种题图空位写法与行尾注释/无注释恢复、不再因“骨架语句不一致”或锚点格式差异批量清空原答而跳过沙箱；错题卡片坚持极简原则（整行原答 + 联系上下文的错因 + 最小差异修改建议如 `upper → lower`，过滤无意义的未验证卡片与沙箱过程废话）。
- **复用策略**：延续现有低细节优先 + 最多一次按需高清复核（静态图片）、12 秒长短片分界与局部复核（视频）、0 次模型调用的本机模板复验及缓存重放链路。

## 当前 Git 与工作区状态

- **分支与 HEAD**：`master`，当前 `HEAD` 为 `ea28596 修复图片填空漏标重试、骨架解析兼容与错题原答回显`（领先 `origin/master` 17 个提交）；工作区另有 12.13 凌晨完成的 **P134–P140 + 极简错题卡片 + `gets` 全局兼容 + 放宽门禁** 未提交改动待确认提交。
- **本轮已完成里程碑**：
  - `925b696`（P132）：多空逻辑归因 5 次沙箱预算边界补强与压测；用户核对文件样例零调用自动采纳；工作模式缺源码精简重试与首答完整遇重试截断保留首答。
  - `6075ba0`（P133）：12 秒内短片显式重点区间 0.5 秒原片局部补抽；长片跨 5 秒要求/输出区 4 帧总预算内双段复核；多图合题稳定图号与原始题干首图防挤出；可信对白规则带段号与时间戳绑定题意清单，校对白后自动失效旧依据。
  - `0b02655` & `ea28596`：修复桌面沙箱窗可见性；增强 `photo_fill.py` / `chat.py` 漏标重试、多种 JSON/空位/引号内空位/中文键名/裸下划线兼容与原答回显。
  - **12.13 工作区待提交（P134–P140 + 放宽门槛与极简卡片终版）**：
    1. **放宽门禁与解析兜底（`photo_fill.py`）**：取消“参考片段代入后与修正版骨架语句不一致”对沙箱的硬阻断；多空题不再因锚点格式差异批量清空原答；兼容行尾 `// 填空题①..⑩`、无数字 `// 填空题`、无注释已填代码恢复、重复语句（`i++ /*[4]*/`）与模板尾分号清理、多余参考编号忽略；终端失败日志升级为打印关键字段摘要。
    2. **沙箱编译与归因打通（`c_sandbox.py`、`fill_analysis.py`）**：`run_c_sandbox` 全局单行兼容固定字符数组的独立 `gets(buf);`（原答与修正版通用，保行号不改源码文件）；编译报 `expected ';'` 且参考片段漏分号时自动补分号打通后续空位验证。
    3. **极简错题卡片与整题讲解美化（`fill_presentation.py`、`fill_review.py`、`python_result_window.py`）**：桌面窗优先极简卡片，去掉沙箱过程噪音，过滤“原答==参考”的未验证废卡片，将「已定位单空」改为 **「逻辑错」**；通用支持**原答展示整行语句 + 修改建议自动剥离公共前后缀只展示最小差异（如 `upper → lower`）**；补齐缺分号上下文解释与对称用例告警；「整题讲解 · 三、样例执行过程推演」改为清晰分行格式。
    4. **协同规则对齐（`GEMINI.md`、`.antigravityrules`、`~/.codex/config.toml`）**：补齐额度安全红线、Codex 默认 `gpt-6.3-astra` / `medium` 与前台可视化运行要求。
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

1. **本地 Git 存档**：确认后将 12.13 工作区全部改动（P134–P140 + 放宽门禁 + 极简卡片 + `gets` 全局兼容 + 规则与交接文档）做一次本地 `git commit`（不 `push`）。
2. **多题型真机泛化抽查**：抽查真实手写体、模糊/倾斜、多栏题图，以及 Python 填空题、循环/数组/指针题，验证放宽门禁与极简卡片在不同题型上的稳定性。
3. **滚动视频与复杂题多轮改码抽查**：抽查快/慢滚动录屏、口述规则视频的实际 API 表现，以及复杂题自测预期刷新与 TXT/屏幕输出一致性。
