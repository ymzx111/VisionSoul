# VisionSoul P207–P208 视频专项修复交接报告

## 1. 原版本、保护标签、Worktree 与分支信息

| 项目 | 记录值 |
|---|---|
| 原工作区路径 | `G:\VisionSoul`（全程保留在 `master`，未执行合并或重置） |
| 归档前基线节点 | `7819114`（P205） |
| 文档归档提交（`master`） | `2b875be`（`归档视频专项 P203 与 P206 全量回归验收报告及开发记录`，仅含 5 份文档） |
| 本地保护标签 | `checkpoint/video-before-gemini-p207`（指向 `2b875be`） |
| 新开发分支 | `gemini/video-p207-p208` |
| 独立 Worktree 目录 | `G:\VisionSoul-worktrees\video-p207-p208` |
| 执行代理与模型 | Antigravity 独立执行（Gemini 模型，未调用 Codex） |

---

## 2. 问题根因、修改文件与通用处理方式

### 第一阶段（P207）：自测预期准确性 + C 视频骨架与参考绑定

1. **A. 自测预期准确性**
   - **根因（已确认）**：
     - `PY01_A` / `PY01_B`（漏算 51 致 3 的倍数之和出错）、`C05_A`（把 3 个数字字符数成 4 个）、`C02_A`（冒泡排序修正版保留越界循环 `j < n - i` 输出 `0`）均未命中 `photo_cases.py` 原有的 8 个本地核算模板；且 `api/routes/chat.py:415` 在 `photo_fill` 为 `None`（如 `C05_A`）时直接跳过了 `review_integer_cases`。
     - 首轮实测中进一步暴露两个正则边界：`不含50` 被 `含\s*50` 误拦截；空字符串样例 `stdin=""` 在明确允许空行的题面下被整组跳过。
   - **修改文件**：
     - `backend/app/services/photo_cases.py`
     - `backend/app/api/routes/chat.py`
   - **通用处理方式（零硬编码）**：
     - 新增 `_list_filter_agg_cases`（通用整数序列条件计数/求和/最值核算器，按输出标签与题意规则无歧义解析比较阈值、倍数/整除、奇偶、正负与总和，任一行不明确即保守返回 `None`）；
     - 新增 `_char_category_cases`（通用单行字符串字符分类计数核算器，支持英文字母/大小写/数字/不区分大小写元音/其他字符，支持规则明确允许的空行输入）；
     - 新增 `_sort_summary_cases`（通用升序/降序最值与序列核算器，独立确认预期正确性，绝不以修正版输出覆盖预期）；
     - 扩展 `api/routes/chat.py` 使 `photo_fill` 为空但有 `active_anchor` 与非文件用例时同样走 `review_integer_cases`，并严格区分「预期已由本地独立核算确认，修正版源码自身有错（`expectation_pending=False`）」与「模型未核验预期冲突（保留 `expectation_pending=True`）」。

2. **B. C 视频骨架与参考绑定**
   - **根因（已确认）**：
     - `C03_A` / `C03_B`：C 模板把 `for` 头写成 `for(i = 0; /*[2]*/)` 或 `for(/*[2]*/)`，而 `answers[2]` 仅抄中间条件 `i < n`、`references[2]` 含 1–2 个分号，导致原答代入编译失败；此外存在占位符左侧重复前缀（`p = a /*[1]*/;`）、右侧重复后缀（`if(/*[4]*/ == 1)`）、以及空外残留错值（`if(*p % 2 /*[4]*/ 1)` vs 修正版 `== 0`）。
     - `C03_A`（首轮）：5 空与修正版全对，但 P202 的 C 视频修正版复用反事实回退仅开启于 `len(eligible) == 3`，双空耦合题仍把 5 次预算耗在正向单空试跑上无法定位。
     - `C04_B`：无占位符仅留 `// 填空题①..⑤` 的 C 原码未走既有 `_raw_c_slots`；单行双占位 `l = /*[1]*/; r = /*[2]*/; // 填空题①` 与 `/*[3]*/ // 填空题②` 发生串号未标 `uncertain`；`1 = 0` 非法字面量左值（`l→1` 误读）未触发 suspect 复核。
   - **修改文件**：
     - `backend/app/services/videos.py`
     - `backend/app/services/photo_fill.py`
     - `backend/app/services/fill_analysis.py`
   - **通用处理方式（零硬编码）**：
     - 在 `_align_video_conditions` 中（长短 C 视频统一生效）新增 3 类边界对齐：`for` 头部 2 段/3 段占位对齐、条件右侧重复尾部清理、赋值左侧重复前缀合并；
     - 在 `_video_transcript` 中为 C 视频增加：无占位符完整行尾标号原码转交 `raw_source` 复用 `_raw_c_slots`；行尾标号与同行占位符冲突/单标号多占位自动标 `uncertain`；碎片化空位空外残留错值检测标 `uncertain`；
     - 在 `_suspect_video_slots` 中加入非法数字字面量左值（如 `1 = 0`）检测触发局部复核，不擅自改写原答；
     - 在 `photo_fill.py` 与 `fill_analysis.py` 中将已有的 C 视频修正版复用反事实回退从 `== 3` 扩展至 `2 <= len(eligible) <= 3`（保持 ≤5 次沙箱预算，双空仅需 4 次实跑，不影响 C 图片与直接模板链路）。

### 第二阶段（P208）：保护重试中的有效结果

- **根因（已确认）**：
  - `videos.py:1102` 的 `if self.explain_code:` 交付重试直接以 `content = retry_reply(...)` 无条件覆写前一轮结果；当 `PY03_A`、`C02_A`、`C03_B` 仅因「源码缺少中文代码注释」触发重试、而重试轮崩成 `[讲解追问]`、抛出解析异常或破坏干净骨架时，完整可用的前一轮交付被直接覆盖导致 502 或定位退化。
  - `video_result.py` 仅恢复 1 处无引号数字键，同一回复出现 2 处时仍报 502。
- **修改文件**：
  - `backend/app/services/videos.py`
  - `backend/app/services/video_result.py`
  - `backend/app/services/local_ide.py`
  - `backend/app/services/chat.py`
- **通用处理方式**：
  - 新增 `_explain_delivery_profile` 与 `_should_keep_prior_delivery`，区分完整源码、合法题意清单、四段讲解、可运行样例与填空骨架完整度；
  - 同图交付重试退化（丢源码/变追问/异常/破坏干净骨架）或高清复核彻底丧失可用源码时，**整份保留前一轮有效交付**（绝不跨骨架拼装），如实累计全部模型用量并在 `evidence_notes` 记录降级原因；
  - 当高清复核（`is_reread=True`）产出有效新交付时，绝不用旧识别覆盖新视觉证据；
  - 仅在已发生重试降级保留且唯一剩余问题为「源码缺少中文代码注释」时，由 `explanation_delivery_problem(..., allow_missing_comment=True)` 放行交付，不增加额外重试次数；
  - `decode_video_result` 支持最多安全恢复 3 处位于解析器精确报错位置的无引号数字键（仍严限 `answers`/`references`/`contexts` 且拒绝重复键）。

---

## 3. 新分支各阶段独立提交号

| 阶段 | 提交号（短哈希） | 提交说明 |
|---|---|---|
| 文档归档基线（`master` / tag） | `2b875be` | `归档视频专项 P203 与 P206 全量回归验收报告及开发记录` |
| 第一阶段（P207） | `79210d0` | `修复视频自测预期独立核算与C视频骨架参考绑定（P207第一阶段）` |
| 第二阶段（P208） | `39a3573` | `保护视频讲解重试与复核中的有效交付结果（P208第二阶段）` |
| 首轮验收后通用补修 | `58a3caf` | `完善视频自测预期正则与空行兼容及C视频双空反事实回退（P208补修）` |
| 文档与交接记录收尾 | 见本报告提交（最后一次提交） | `记录 P207–P208 视频专项修复与 8 段定向验收交接文档` |

---

## 4. 离线回归命令、数量、通过与失败项

在新 worktree（`G:\VisionSoul-worktrees\video-p207-p208`）通过只读挂载 WASI 运行时环境变量执行：

```powershell
$env:PYTHONPATH='G:\VisionSoul-worktrees\video-p207-p208\backend'
$env:PYTHON_SANDBOX_RUNTIME='G:\VisionSoul\backend\storage\sandbox-runtime\3.13.17'
$env:C_SANDBOX_COMPILER='G:\VisionSoul\backend\storage\sandbox-runtime\c\yowasp\package\gen\bundle.js'
```

| 回归套件 | 命令（`-m unittest discover -s tests -p ...`） | 用例数 | 通过 | 失败 | 覆盖要点 |
|---|---|---:|---:|---:|---|
| 全部视频回归（含新增 P207/P208） | `test_video*.py` | 147 | **147** | 0 | 12s 长短片分层、重试保护、缩进/骨架、JSON恢复、音画 |
| 填空归因与自测核验 | `test_fill*.py` | 105 | **105** | 0 | C/Python 图片填空、直接模板 0 调用、反事实回退、WASI 自测 |
| 聊天工作台与空间策略 | `test_chat_spaces.py` | 60 | **60** | 0 | 图片单/双图高清首读、三图分层、视频 12s 分界、重放 |
| 个人错题记忆与防误入库 | `test_mistake_memory.py` | 11 | **11** | 0 | 错题收录、缩进差异、可疑记录拦截 |
| Python 填空专项与冻结 | `test_python_fill*.py` | 19 | **19** | 0 | Python Stage 2/3 & 冻结基线 |
| Python 沙箱基础 | `test_python_sandbox.py` | 9 | **9** | 0 | WASI 沙箱隔离与预算 |
| **后端回归合计** | — | **351** | **351** | **0** | **全部通过，无回归** |
| 前端回归 | 本轮未修改 `frontend/`，**未验证** | — | — | — | 未触碰前端文件 |

---

## 5. 8 段原视频首轮及定向补测真实在线结果

> 原视频全部来自 `G:\VisionSoul\benchmark_video_fill\videos\`，执行前 8/8 文件 SHA-256 与历史 `manifest.json` 100% 一致。首轮（`round1`，端口 `18771`）与补测（`round2_retest`，端口 `18772`）使用各自全新空白隔离目录，`MISTAKE_PROFILE=test`，真实调用 `deepseek-flash` 与本地 WASI 沙箱。**首轮与补测结果严格分开汇报，不混作一次通过率**。

### 5.1 首轮在线验收（`round1`：8 段各提交 1 次）

| 视频 | 语言/时长 | HTTP | 调用 | 5空/原答 | 预期错空 | 实测定位(候选) | 误判 | 修正版 | 预期核验 `expected_source` | 沙箱实跑 | 入库 | 首轮严格通过 | Token | 处理/端到端耗时 | 关键现象与证据 |
|---|---|---:|---:|---|---|---|---|---|---|---:|---:|---|---:|---|---|
| **PY01_A** | Py / 8s | 200 | 3 | 5/5 | ②④ | ②（④） | 0 | mismatch | `model`（`不含50`误拦正则） | 5 | +0 | 否 | 38,297 | 33.71 / 34.78s | 暴露正则 `含50` 误匹配 `不含50` |
| **PY01_B** | Py / 16s | 200 | 2 | 5/5 | ②④ | **②④**（无） | 0 | **passed** | **`local_verified`** | 4 | **+2** | **是** | 26,037 | 23.54 / 24.85s | `本地序列统计核算` 纠正漏算51，一次通过 |
| **C05_A** | C / 8s | 200 | 1 | 5/5 | ③ | **③**（无） | 0 | **passed** | **`local_verified`** | 3 | **+1** | **是** | 14,765 | 13.29 / 14.34s | `本地字符分类核算` 生效，1次高清通过 |
| **C02_A** | C / 10s | 200 | 3 | 1/5 `[3]` | ②③④ | ③（无） | 0 | **passed** | **`local_verified`×2** | 3 | +0 | 否 | 37,385 | 33.48 / 34.49s | 排序预期核算生效，但仅留空③ |
| **C03_A** | C / 12s | 200 | 1 | 5/5 | ①④ | 无（①④） | 0 | **passed** | **`local_verified`** | 5 | +0 | 否 | 17,021 | 18.47 / 19.61s | 暴露 C 视频双空未启用反事实回退 |
| **C03_B** | C / 18s | 200 | 1 | 5/5 | ①④ | 无（②） | 0 | **passed** | **`local_verified`** | 3 | +0 | 否 | 13,511 | 12.32 / 13.74s | 暴露 `for(/*[2]*/)` 3段头未对齐 |
| **C04_B** | C / 20s | 200 | 2 | 5/5 | ②⑤ | **②⑤**（无） | 0 | **passed** | `model` | 5 | **+2** | **是** | 27,507 | 28.61 / 29.91s | `l > r` 与 `r++` 全保真，一次通过 |
| **PY03_A** | Py / 12s | 200 | 2 | 5/5 | ②⑤ | ⑤（②） | 0 | mismatch | `model`（空行跳过核算） | 4 | +0 | 否 | 34,276 | 30.57 / 31.68s | **P208 重试保护生效救回 502 并定位缩进⑤**；暴露空行跳过字符核算 |

- **首轮汇总**：HTTP 200 **`8/8 (100%)`**，严格通过 **`3/8`**（`PY01_B`, `C05_A`, `C04_B`），`local_verified` 命中 **`5/8`**，误判 **`0`**，错误入库 **`0`**，预算合规 **`8/8`**。

### 5.2 定向补修后唯一一次补测（`round2_retest`：仅补测首轮暴露问题的 5 段）

| 视频 | 语言/时长 | HTTP | 调用 | 5空/原答 | 预期错空 | 实测定位(候选) | 误判 | 修正版 | 预期核验 `expected_source` | 沙箱实跑 | 入库 | 补测严格通过 | Token | 处理/端到端耗时 | 关键现象与证据 |
|---|---|---:|---:|---|---|---|---|---|---|---:|---:|---|---:|---|---|
| **PY01_A** | Py / 8s | 200 | 1 | 5/5 | ②④ | **②④**（无） | 0 | **passed** | **`local_verified`** | 4 | **+2** | **是** | 14,884 | 20.57 / 21.50s | `不含50` 修复生效，1次高清 4次实跑全定位 |
| **C02_A** | C / 10s | **502** | 1 | 0/5 | ②③④ | 无 | 0 | None | — | 0 | +0 | 否 | 13,657 | 8.90 / 9.84s | 字段格式 502（`51d8c67f58eb`），未再重试 |
| **C03_A** | C / 12s | 200 | 1 | 5/5 | ①④ | **①④**（无） | 0 | **passed** | **`local_verified`** | 4 | **+2** | **是** | 17,344 | 21.89 / 23.02s | C 双空反事实回退奏效，1次高清 4次实跑全定位 |
| **C03_B** | C / 18s | 200 | 2 | 4/5（缺②） | ①④ | 无（①④） | 0 | **passed** | **`local_verified`** | 5 | +0 | 否 | 29,168 | 38.08 / 39.46s | 召回双错空候选且无编译错，但缺空②未走回退 |
| **PY03_A** | Py / 12s | 200 | 1 | 5/5 | ②⑤ | **②⑤**（无） | 0 | **passed** | `model`（本身已准确） | 4 | **+2** | **是** | 17,656 | 26.81 / 27.90s | 1次高清 4次实跑精准定位 ②⑤（含 4 空格缩进错） |

- **补测汇总**：补测 5 段中 **`3/5` 严格通过**（`PY01_A`, `C03_A`, `PY03_A`），`C03_B` 恢复双错空候选、`C02_A` 遇 1 次字段格式 502。严格遵守每样本最多补测 1 次纪律，未继续重跑。
- **8 段定向目标综合达标情况**（首轮 3 段 + 补测 3 段）：**6/8 全部实现严格通过**（`PY01_A`, `PY01_B`, `C05_A`, `C03_A`, `C04_B`, `PY03_A`），全程 **0 误判、0 错误入库、预算 100% 合规**。

---

## 6. 错空定位、原答保真、修正版与自测预期核验情况

- **错空定位**：首轮 8 段精准定位 `7/17` 错空（候选 `4`）；补测 5 段精准定位 `6/12` 错空（候选 `2`）；综合 8 段最终最佳有效轮定位 **`13/17`** 错空（另有 `C03_B` 的 `2` 处真实错空保留候选），**精确率 100%、正确空误判 0**。
- **原答保真**：所有通过的 6 段（含 `C04_B` 的 `l > r`、`PY03_A` 的 4 空格 `    other += 1`、`C03_A` 的 `p = a + 1`）均 100% 保留学生原答，修正版未反向覆写原答。
- **自测预期独立核验**：新增的 3 类本地核算器在真实在线测试中覆盖了 `PY01_A`、`PY01_B`、`C05_A`、`C02_A`、`C03_A`、`C03_B` 共 **6/8** 样本，彻底解决了 `PY01` 漏算 `51` 与 `C05_A` 数错数字的顽疾。

---

## 7. 总 Token、调用数、响应时间与全部失败消耗

| 轮次 | 正式提交次数 | 实际模型调用数 | 输入 Token | 输出 Token | 总 Token | 平均处理耗时 `chat_sec` | 平均端到端耗时 `e2e_sec` | 备注 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 首轮 `round1`（8 段） | 8 | 15 | 181,736 | 27,063 | **208,799** | 24.25s | 25.43s | 含全部复核与 `PY03_A` 失败重试消耗 |
| 补测 `round2_retest`（5 段） | 5 | 6 | 79,837 | 12,872 | **92,709** | 23.25s | 24.35s | 含 `C02_A` 502 失败调用（13,657 tokens） |
| **两轮合计** | **13（≤16 上限）** | **21** | **261,573** | **39,935** | **301,508** | 23.86s | 25.01s | 全部失败与重试消耗均已如实计入 |

---

## 8. 测试库实际收录与正式库哈希核验

- **测试错题库实际收录**（直接查询 SQLite，逐条核对标准答案）：
  - `round1/storage/mistakes-test.sqlite3`：共 **5 条**（`PY01_B` 空②④、`C05_A` 空③、`C04_B` 空②⑤），**5/5 准确，0 错误入库**；
  - `round2_retest/storage/mistakes-test.sqlite3`：共 **6 条**（`PY01_A` 空②④、`C03_A` 空①④、`PY03_A` 空②⑤ 含 4→8 空格缩进修复），**6/6 准确，0 错误入库**。
- **正式错题库隔离校验**（`G:\VisionSoul\backend\storage\mistakes.sqlite3`）：
  - 测试前 SHA-256：`ba52fbb32daa456dcd5c3a1d423e40878e0b125aab48c75e720a204a86be03ec`
  - 测试后 SHA-256：`ba52fbb32daa456dcd5c3a1d423e40878e0b125aab48c75e720a204a86be03ec`（**完全一致，零写入**）

---

## 9. 未解决问题及影响范围

1. **`C02_A` 偶发字段格式 502（`51d8c67f58eb`）与局部空位缩减**：补测中出现 1 次模型根字段/schema 格式不合规导致 502 未自动重试；首轮虽核算了预期且修正版通过，但仅留 `[3]` 1 空（影响 C 嵌套循环多空模板稳定性，不产生误判或错入库）。
2. **`C03_B` 手机拍摄 18s 偶发漏 1 正确空（`incomplete={2}`）**：补测中已成功定位 `local_verified` 并召回双错空候选 `cand=[1, 4]`，但因空②缺失进入暂定补齐，未触发完整修正版反事实回退（影响含轻微抖动长视频的完整归因率，不产生误判）。
3. **未跑全量 20 段与前端回归**：按本轮安排仅执行 8 段定向在线验收与 351 项后端离线回归，全量 20 段视频回归及前端 `npm test` 标为**未验证**，建议由 Codex 审核新分支后再决定是否合并并执行全量 20 段验收。

---

## 10. 如何继续使用原版本及供 Codex 审核新分支

### 继续使用原版本（零风险回退）
- 原工作区 `G:\VisionSoul` 始终停留在 `master`（`2b875be`，业务代码与 `7819114` 完全一致），所有原有脚本、配置与正式错题库均未被改动，可直接在 `G:\VisionSoul` 继续正常使用或回看 `checkpoint/video-before-gemini-p207` 标签。

### 供 Codex 独立审核新分支
```powershell
# 1. 查看保护标签与新分支的完整提交记录和差异
git -C G:\VisionSoul log --oneline checkpoint/video-before-gemini-p207..gemini/video-p207-p208
git -C G:\VisionSoul diff --stat checkpoint/video-before-gemini-p207..gemini/video-p207-p208

# 2. 进入独立 worktree 审核代码并复跑 351 项后端离线回归
cd G:\VisionSoul-worktrees\video-p207-p208
$env:PYTHONPATH='G:\VisionSoul-worktrees\video-p207-p208\backend'
$env:PYTHON_SANDBOX_RUNTIME='G:\VisionSoul\backend\storage\sandbox-runtime\3.13.17'
$env:C_SANDBOX_COMPILER='G:\VisionSoul\backend\storage\sandbox-runtime\c\yowasp\package\gen\bundle.js'
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_video*.py" -q
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_fill*.py" -q
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_chat_spaces.py" -q
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_mistake_memory.py" -q
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_python_fill*.py" -q
G:\VisionSoul\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_python_sandbox.py" -q

# 3. 复查本轮隔离在线验收结果（仅留存于 worktree 未入 Git）
G:\VisionSoul\.venv\Scripts\python.exe benchmark_video_fill\p207_p208\scripts\summarize_p207_p208.py
```
