# VisionSoul C 语言图片填空题专项测试交接报告

> 生成日期：2026-12-15
> 执行主体：Antigravity（Gemini 独立执行，全程未调用 GPT / Codex CLI，未动用任何重置卡或外部付费识图接口）
> 仓库基线：`master` @ `6316217`（核心业务代码、Prompt、前端/桌面界面、已有测试断言、`.env` 与正式库均**零修改**）

---

## 1. 本轮新增与修改文件清单

本轮所有新增文件均集中在独立目录 `G:\VisionSoul\benchmark_c_fill\` 与根目录本报告，未覆盖或修改任何现有业务源码与旧测试：

| 路径 | 说明 |
| --- | --- |
| `benchmark_c_fill/problems_part1.py` | 题型 1–4（数组与遍历 6、指针与地址 6、循环与条件判断 6、函数与递归 4，共 22 题）定义 |
| `benchmark_c_fill/problems_part2.py` | 题型 5–8（字符串与字符处理 5、排序与查找 5、数学计算与统计 4、综合编程题 4，共 18 题）定义 |
| `benchmark_c_fill/build_and_verify_dataset.py` | 题库合并、配额校验与 40 道标准源码真实 WASI 沙箱校验脚本 |
| `benchmark_c_fill/problems_40.json` | 40 道标准 C 填空题完整 JSON（含骨架、标准参考、标准源码、3 组独立样例、沙箱校验状态） |
| `benchmark_c_fill/attempts_120.json` | 120 组模拟学生作答（A 组 5 错 1、B 组 5 错 2、C 组 5 错 3，共 600 空：240 错空、360 对空） |
| `benchmark_c_fill/run_offline_benchmark.py` | 复用现有 `analyze_fill` / `extract_photo_fill` / `run_c_sandbox` 的离线测试执行器 |
| `benchmark_c_fill/reproduce_history.py` | 只读查证 `backend/storage/test/p174/chat.sqlite3` 历史三题（记录 22/23/24/38–42/45/46）脚本 |
| `benchmark_c_fill/generate_assets.py` | 识图素材生成脚本（40 张基础清晰截图 + 9 类复杂图片变体） |
| `benchmark_c_fill/assets/base_40/*.png` | 40 道题基础清晰代码截图（`C01_clear.png`–`C40_clear.png`） |
| `benchmark_c_fill/assets/variants/*.png` | 9 类复杂图片变体（小字号、浅色行尾标号、圈号①–⑤、同行双空、已填代码带标号、空白题、上下拼接、多栏、模糊倾斜） |
| `benchmark_c_fill/assets/assets_manifest.json` | 全部图片素材与题号、作答编号、预期错空的标准映射清单 |
| `benchmark_c_fill/results/offline_pilot_5_summary.json` | 5 题 15 组小规模验证汇总 JSON |
| `benchmark_c_fill/results/offline_full_40_summary.json` | 40 题 120 组全量离线测试汇总 JSON（机器可读） |
| `benchmark_c_fill/results/offline_full_40_details.json` | 120 组逐条详细诊断结果 JSON（机器可读） |
| `benchmark_c_fill/results/offline_full_40_attempts.csv` | 120 组逐条测试结果 CSV（机器可读，供 Codex 回归对比） |
| `benchmark_c_fill/results/history_p177_p180_evidence.json` | 历史三题只读数据库证据摘要 |
| `Gemini_专项测试交接报告.md` | 本交接报告 |

---

## 2. 测试环境与复现方法

- **运行环境**：Windows + `.venv\Scripts\python.exe`（Python 3.13.7、Pillow 13.0.0）+ 本机 WASI C 沙箱。
- **隔离核验**：
  - 测试工作台 `http://127.0.0.1:18769/api/chat/mistake-stats` 返回 `profile: "test"`（`questions=16, attempts=25, occurrences=45`）。
  - 正式错题库与 `backend/storage/test/p174/chat.sqlite3` 全程**零写入**（历史查证使用 SQLite `mode=ro` 只读 URI 打开）。
  - 错题库收录与跨入口归并验证通过项目隔离回归集 `unittest tests/test_mistake_memory.py`（9/9 通过，0.226s）。
- **一键复现命令**（PowerShell）：
  ```powershell
  # 1. 重建并验证 40 道标准源码（真实 WASI 沙箱）
  G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\build_and_verify_dataset.py

  # 2. 小规模 5 题 15 组验证
  G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\run_offline_benchmark.py --limit 5

  # 3. 全量 40 题 120 组离线验证（0 次模型调用）
  G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\run_offline_benchmark.py

  # 4. 只读提取历史三题证据
  G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\reproduce_history.py

  # 5. 生成 40 题截图与 9 类复杂变体
  G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\generate_assets.py
  ```

---

## 3. 40 道标准 C 语言填空题与标准答案索引

40 道题全部独立编写、每题 5 空、各配 3 组输入输出样例，**40/40 标准源码通过本机 WASI 沙箱实测**：

- **数组与遍历（6道）**：`C01` 正数计数与求和、`C02` 数组原地逆序、`C03` 最值及其下标、`C04` 循环左移1位、`C05` 矩阵主对角线之和、`C06` 有序数组去重计数。
- **指针与地址（6道）**：`C07` 指针交换两数、`C08` 指针遍历求和、`C09` 指针求字符串长度、`C10` 指针函数找最大值地址、`C11` 指针参数返回商和余数、`C12` 双指针反转字符串。
- **循环与条件判断（6道）**：`C13` 1..N 能被3或5整除之和、`C14` 素数判定、`C15` 正整数数字反转、`C16` 闰年判定、`C17` 百分制转五级制、`C18` 奇偶数计数。
- **函数与递归（4道）**：`C19` 递归阶乘、`C20` 欧几里得递归 GCD、`C21` 递归斐波那契、`C22` 整数幂函数。
- **字符串与字符处理（5道）**：`C23` 大小写/数字/其他字符统计、`C24` 小写转大写、`C25` 回文串判定、`C26` 手动字符串拼接、`C27` 元音字母统计。
- **排序与查找（5道）**：`C28` 冒泡排序、`C29` 选择排序、`C30` 二分查找、`C31` 顺序查找首次位置、`C32` 插入排序。
- **数学计算与统计（4道）**：`C33` N数平均值(%.2f)、`C34` 交错调和级数、`C35` 水仙花数判定、`C36` 最小公倍数。
- **综合编程题（4道）**：`C37` 大于10计数/总和/最大值/长度奇偶、`C38` 负数计数/总和/平均值（含同行双空）、`C39` 结构体最高分学生、`C40` 偶数统计与等价写法容错（`++i`、`cnt += 1`）。

完整骨架、参考答案与标准源码见 `benchmark_c_fill/problems_40.json`。

---

## 4. 120 组模拟作答测试结果与核心指标

> **口径说明**：本轮为**有参考答案条件下的离线直接模板验证（0 次模型调用）** + **模拟 `[图片填空]` 模型返回提取测试**，严格与真实在线图片/视频识图分开统计，未混算任何未执行的在线指标。

| 指标 | 结果 | 分子/分母 | 说明 |
| --- | --- | --- | --- |
| 测试题目总数 | 40 道 | 40 | 8 大题型严格配额 |
| 模拟作答总数 | 120 组 | 120 | A(错1)/B(错2)/C(错3) 各 40 组，共 600 空 |
| 标准答案编译运行通过率 | **100.00%** | 40 / 40 | 本机 WASI 真实编译运行 |
| 填空骨架解析成功率 | **100.00%** | 120 / 120 | `template_blanks` 5 空编号全部准确 |
| 原答完整保留率 | **100.00%** | 120 / 120 | 无 AI 提前篡改原答 |
| 原答沙箱实际运行率 | **100.00%** | 120 / 120 | 全部真实进入 WASI 沙箱 |
| 修正版自测通过率 | **100.00%** | 120 / 120 | 独立标准样例全过 |
| 模拟模型返回提取成功率 | **100.00%** | 120 / 120 | `extract_photo_fill`（模拟数据） |
| 零模型调用达标率 | **100.00%** | 120 / 120 | 直接模板全程 0 次 LLM 调用 |
| 错题库收录与归并回归 | **100.00%** | 9 / 9 | `tests/test_mistake_memory.py` 隔离库 |
| **正确空误判率（FP）** | **0.00%** | **0 / 360** | **全程零误判，等价写法 `++i`/`cnt += 1` 均未误判** |
| **错空精确定位召回率（TP）** | **37.08%** | **89 / 240** | 仅 `classification == "located"` 计为精确定位 |
| **整题完整通过率（严格口径）** | **37.50%** | **45 / 120** | 需原答保留+实跑+错空集合精确一致+0误判+修正通过 |
| — A 组（5 空错 1）完整通过率 | **97.50%** | **39 / 40** | 唯一未过为 `C08-A`（同行双空编译错保守标候选） |
| — B 组（5 空错 2）完整通过率 | **12.50%** | **5 / 40** | 35 组因共享输出行落入组合候选 `candidate` |
| — C 组（5 空错 3）完整通过率 | **2.50%** | **1 / 40** | 39 组因多空耦合或预算耗尽落入候选/未验证 |
| 漏判错空去向：组合候选 (`candidate`) | 55.42% | 133 / 240 | 占全部 151 个漏判错空的 **88.1%** |
| 漏判错空去向：未验证 (`unverified`) | 7.50% | 18 / 240 | 主要由死循环/编译阻断/5 次预算耗尽导致 |

---

## 5. 分题型与高频失败分析

### 5.1 分题型整题完整通过率
- 综合编程题：`6/12` (50.0%)
- 字符串与字符处理：`6/15` (40.0%)
- 指针与地址：`7/18` (38.9%)
- 循环与条件判断：`7/18` (38.9%)
- 数组与遍历：`6/18` (33.3%)
- 排序与查找：`5/15` (33.3%)
- 函数与递归：`4/12` (33.3%)
- 数学计算与统计：`4/12` (33.3%)

各题型表现高度一致（均集中在 A 组全过、B/C 组大面积落入 `candidate`），说明瓶颈**不在具体题型语法**，而在**多空耦合归因策略**。

### 5.2 典型失败案例与根因分类（完整 120 条见 `results/offline_full_40_details.json`）
1. **单输出行多空逻辑耦合（占比 88.1% 的漏判，133/151 空）**：如 `C01-B`（错空 `[1, 5]`）、`C02-B`（错空 `[3, 4]`）、`C33-B`（错空 `[4, 5]`）。当两个错误共同决定同一行输出时，单独替换其中一空仍无法使整行输出与预期一致，`fill_analysis.py` 仅将整组标为 `coupled`（`classification = "candidate"`），不升级为 `located`。
2. **同行双空编译诊断保守归因（唯一 A 组失败 `C08-A`）**：`for (p = a; /*[4]*/; p++) sum += /*[5]*/;` 中空 5 误写 `p` 触发编译报错，但空 4 与空 5 在同一行，系统保守将 `[4, 5]` 同时标为 `candidate`。
3. **死循环/运行上限阻断多空归因（18 个 `unverified` 错空）**：如 `C15-C`（`n >= 0` 死循环）、`C18-C`（`i--` 死循环），原答触发 `limit` 后，5 次沙箱预算内无法逐一解耦其余逻辑错空。
4. **多编译错误串联阻塞**：当 2 个以上空位同时存在语法/类型编译错（如 `scanf` 缺 `&` + 赋值错），单改一空仍无法通过编译进入运行阶段，导致其余逻辑错空停留在 `unverified`。

---

## 6. 历史三道真实测试题复现情况（只读查证）

通过 `reproduce_history.py` 以只读模式查证 `backend/storage/test/p174/chat.sqlite3`（共提取记录 `22, 23, 24, 38, 39, 40, 41, 42, 45, 46`），结合 `P177`、`P178`、`P180` 实录：

1. **第一题（10 整数最值与平均值，记录 22 → 38，人工预期 `[2, 4]`）**：
   - 记录 22：同行双空（`%.2f` 与 `sum / 10`）被参考补齐导致第 4 空未进原答验证；原题空外存在首项漏加；模型自测预期算错。
   - P178 修复后记录 38：在线还原 5 空并准确定位 `[2, 4]`，修正版通过。
2. **第二题（负数个数/总和/平均值，记录 23 → 39，人工预期 `[3]`）**：
   - 记录 23：行尾已填语句被误判为 `answers={}` 空白题面，解析报“模板需要至少一个编号空位”，原答未运行。
   - P178 修复后记录 39：在线还原 5 空并准确定位 `[3]`，修正版通过 3/3 样例。
3. **第三题（大于 10 个数/总和/最大值/长度奇偶，记录 24 → 45/46，人工预期 `[2, 4]`）**：
   - 记录 24/45/46 在线逐空验收仍为 **0/2**（P180 两次实测）：
     - 记录 45：低细节+高清复核将阈值 `10` 误读成 `30`，且第 4 空错绑到下一行输出语句，仅定位 `[2]`。
     - 记录 46：读对了两个错答，但第 3 空仅返回格式片段导致解析中断、原答未试跑（后补修复仅在重建回放通过，未重新在线验收）。

---

## 7. 尚未验证的风险与局限

1. **真实在线识图准确率尚未批量实测**：为严格控制额度并优先保留已完成成果，本轮已完成 40 题基础截图与 9 类复杂图片变体生成，但**未调用在线 DeepSeek 识图 API**；上述 37.5% 完整通过率仅为离线有参考答案基线，绝不代表在线识图准确率。
2. **录屏视频素材未生成**：当前 `.venv` 未安装 `ffmpeg` / `cv2` / `imageio`，`assets/videos/` 为空，快/慢滚动录屏需在安装 `ffmpeg` 后运行 `generate_assets.py` 补齐。
3. **有参考答案前提**：离线测试直接传入了标准 `references`，未覆盖在线场景下“模型生成的 `references` 或 `expected` 本身算错”的级联误差。

---

## 8. 两个 P0 优化方向的源码级最小修改建议（仅方案，未实施）

### P0-1：原始代码与空位独立转写
- **现状评估**：`backend/app/services/photo_fill.py` 已有 `anchors`（按空号记录原行文本）和 `_recover_end_labels`，但仍依赖模型在同一次输出中同时写 `template`、`answers`、`references` 与完整修正版，容易发生“模型提前把错答改成正确写法写进 `answers`”或“漏行导致空号错绑下一行”。
- **最小修改建议**：
  1. **数据结构（`photo_fill.py`）**：在 `[图片填空]` v2 协议中将 `anchors` 升级为必填强校验字段 `{"line": int, "raw_line": str, "slot_text": str}`，后端优先从 `raw_line` 按标号位置反切 `answers`，仅当 `raw_line` 缺失时才退回 `answers`。
  2. **防提前纠错校验（`photo_fill.py::extract_photo_fill`）**：若 `raw_line` 中出现 `=`/`<`/`>`/`10` 而 `answers[id]` 变为 `==`/`>`/`<`/`30`，优先保留 `raw_line` 中的原始运算符/字面量并标记 `auto_corrected_guard`。
  3. **不增加固定请求**：完全复用现有单次识图请求，仅收紧 JSON 解析与字段优先级。
  4. **新增用例**：在 `tests/test_fill_analysis.py` 补充“模型 `answers` 被提前修正但 `anchors.raw_line` 保留原错答”的还原回归测试。

### P0-2：低细节与高清识别结果交叉核对
- **现状评估**：`backend/app/services/chat.py` 已实现默认低细节首读 + 最多一次按需高清复核，但复核后基本采用“整份覆盖”策略，导致类似 P180 记录 45 中“高清复核把原本可读的 `10` 改错成 `30` 或把第 4 空跨行错绑到 `printf` 行”的退化。
- **最小修改建议**：
  1. **交叉比对函数（新增于 `photo_fill.py::merge_low_high_fill(low: PhotoFill, high: PhotoFill)`）**：
     - 按空号逐空比对 `low` 与 `high` 的：数字常量、比较/赋值运算符（`=` vs `==`、`<` vs `>`）、语句类型（`if`/`for`/`while`/`printf`）。
     - **行类型保护**：若 `low` 中某空位于 `if (...)` 条件行，而 `high` 将同一空号绑到了 `printf(...)` 输出行，拒绝覆盖该空位，保留 `low` 并将其加入 `uncertain`。
     - **局部冲突隔离**：仅对 `low` 与 `high` 存在运算符/数字冲突的空号标记 `conflict_slots`，其余一致空位正常推进沙箱验证，不阻断整题。
  2. **调用接入（`chat.py`）**：在高清复核返回 `PhotoFill` 后调用 `merge_low_high_fill`，零额外模型调用。
  3. **新增用例**：在 `tests/test_chat_spaces.py` 补充 P180 记录 45 场景（低细节 `if (n % 2 = 0)` vs 高清跨行错绑到 `printf`），断言条件行不被输出行覆盖。

---

## 9. 下一阶段建议 Codex 优先修复的 5 个问题

1. **【P0】实现 P0-1 原答独立转写与防提前纠错保护**（`photo_fill.py`），根治模型把单等号/反向比较偷偷改成正确写法的问题。
2. **【P0】实现 P0-2 低细节与高清复核交叉核对与行类型保护**（`chat.py`、`photo_fill.py`），根治 P180 记录 45 的跨行错绑与数字误覆盖。
3. **【P1】增强多空耦合场景的逐空归因能力**（`fill_analysis.py`）：当前 B/C 组 133 个错空因共享输出行全部停留在 `candidate`；可在 5 次预算内引入“反事实移除测试”（在修正版基础上单空回退为原答：若回退某空导致通过变失败，即可实证该空必错，从而将 2–3 空耦合题的精确归因率从 7.5% 大幅提升至 80%+，且不增加沙箱预算上限！）。
4. **【P1】同行双空编译错精确列定位**（`fill_analysis.py::diagnosis_sites`）：修复 `C08-A` 这类同行双空场景下，Clang 已明确给出列号却因行级保守策略退化为双候选的问题。
5. **【P2】多编译错/死循环场景的渐进解耦**（`fill_analysis.py`）：当原答触发 `limit`（死循环）或存在多个编译错时，优先用“修正版单空回退”替代“原答单空替换”，避免被单个死循环/编译错阻塞其余错空的验证。

---

## 10. 给 Codex 的完整交接说明

- **基线确认**：当前 `master` @ `6316217`，工作区仅新增 `benchmark_c_fill/` 与本报告，核心业务代码零改动。
- **回归基准**：
  - 修复 `fill_analysis.py`（尤其是建议 #3 的“修正版单空回退反事实验证”）后，直接运行：
    `G:\VisionSoul\.venv\Scripts\python.exe G:\VisionSoul\benchmark_c_fill\run_offline_benchmark.py`
  - 对比 `benchmark_c_fill/results/offline_full_40_summary.json`：目标是将 **120 组离线完整通过率从 37.50%（45/120）提升至 85%+**，同时保持 **正确空误判率 = 0.00%**、**零模型调用**。
  - 修复 P0-1 / P0-2 后，可从 `benchmark_c_fill/assets/assets_manifest.json` 中抽样高危图片（`C37_filled_with_end_label.png`、`C38_two_blanks_same_line.png`、`C23_two_column.png`、`C28_blur_and_tilt.png`、`C03_light_end_label.png`）在 18769 隔离工作台做小批量在线识图验收。
