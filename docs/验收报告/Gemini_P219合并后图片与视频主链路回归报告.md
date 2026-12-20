# P219 合并后图片与视频主链路综合回归验收报告

> **结论先行：建议冻结当前 `master`（`9b806e0`）作为比赛收尾版本。**
> 合并后的 `master` 主工作区通过了 **17 个核心模块全部离线自动化回归（0 失败、0 跳过）**，并在隔离测试工作台上完成了 **8 组真实多模态在线回归（2 C 图片 + 2 Python 图片 + 2 C 视频 + 2 Python 视频）**，取得 **8/8（100%）整题严格通过**、**17/17（100%）错空精准定位**、**0 正确空误判**、**17/17 准确入库（0 错误入库）**、**5 次沙箱预算 100% 合规**、**正式错题库 SHA256 完全不变**。（注：8 组属于多模态主链路抽样回归验证，不能等同于全场景 100% 无波动。）

---

## 1. Git 分支与被测版本确认

- **主工作区目录**：`G:\VisionSoul`
- **当前分支 / HEAD**：`master` / `9b806e0`（`P217 修复视频讲解五键 JSON 解析与复核分号丢失误判`）
- **合并前节点 / 回退标签**：`2b875be` / `backup/pre-video-merge-20261219-2b875be`
- **实际加载后端模块**：`G:\VisionSoul\backend\app\__init__.py`
- **操作合规性**：未修改任何业务代码、配置、Prompt 或 `.env`，未执行 Git 提交/切换/推送。

---

## 2. 第一阶段：离线自动化回归结果

覆盖用户指定的全部 **17 个核心测试模块**：
`test_chat_spaces`、`test_image_upload`、`test_fill_analysis`、`test_fill_expectation_accuracy`、`test_python_fill_freeze`、`test_python_fill_stage2`、`test_python_fill_stage3`、`test_mistake_memory`、`test_video_result`、`test_video_transcript`、`test_video_chat`、`test_video_p207_stage1`、`test_video_p208_stage2`、`test_video_p211`、`test_video_p213`、`test_video_p215`、`test_video_p217`。

- **执行说明**：首次未设置 `PYTHONPATH=tests` 时有 4 个模块因相对导入 `test_video`/`test_code_delivery` 报 `ImportError`；补齐 `PYTHONPATH=tests` 后对该 4 个模块（`test_chat_spaces`、`test_fill_analysis`、`test_video_result`、`test_video_chat`）完整补跑，**176/176 OK**；其余 13 个模块 **100% OK**。
- **最终汇总**：**17 个模块全部通过，0 失败、0 跳过**，未修改任何测试断言。

---

## 3. 第二阶段：8 组真实多模态回归逐题对照表

隔离测试工作台：`http://127.0.0.1:18778`（`MISTAKE_PROFILE=test`，全新空白测试库，数据目录 `G:\VisionSoul\benchmark_p219\storage\`）。

| 编号 | 入口类型 | 素材名称 | 策略(首轮帧/图) | 调用 | 识别语言 | 五空 | 预期→定位 | 候选/误判 | 原答/修正版 | 实跑沙箱 | 入库 | 总 Token | 端到端耗时 | 严格通过 |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| C_IMG_1 | C 图片 | 测试18（3）黑底单图 | high (1) | 1 | c | 5 | `[1,3,4]→[1,3,4]` | 0 / 0 | 实跑 / pass | 5 | +3 | 11,832 | 16.32s | **✓** |
| C_IMG_2 | C 图片 | 测试21（3）白底双图 | high (2) | 1 | c | 5 | `[2,3,5]→[2,3,5]` | 0 / 0 | 实跑 / pass | 5 | +3 | 12,534 | 18.69s | **✓** |
| PY_IMG_1 | PY 图片 | P05 单图 | high (1) | 1 | python | 5 | `[2,4]→[2,4]` | 0 / 0 | 实跑 / pass | 4 | +2 | 11,565 | 19.88s | **✓** |
| PY_IMG_2 | PY 图片 | P07 双图 | high (2) | 2 | python | 5 | `[2,5]→[2,5]` | 0 / 0 | 实跑 / pass | 4 | +2 | 24,939 | 25.16s | **✓** |
| C_VID_1 | C 视频 | C04_A (16s 慢滚) | low (17)+复核 | 2 | c | 5 | `[2,5]→[2,5]` | 0 / 0 | 实跑 / pass | 5 | +2 | 28,164 | 26.94s | **✓** |
| C_VID_2 | C 视频 | C04_B (20s 回看) | low (21)+复核 | 3 | c | 5 | `[2,5]→[2,5]` | 0 / 0 | 实跑 / pass | 5 | +2 | 46,485 | 36.59s | **✓** |
| PY_VID_1 | PY 视频 | PY03_B (18s 手机拍) | low (19)+复核 | 2 | python | 5 | `[2,5]→[2,5]` | 0 / 0 | 实跑 / pass | 4 | +2 | 28,981 | 23.48s | **✓** |
| PY_VID_2 | PY 视频 | PY05_A (8s 静态) | high (9) | 1 | python | 5 | `[4]→[4]` | 0 / 0 | 实跑 / pass | 3 | +1 | 14,765 | 13.01s | **✓** |

---

## 4. 四类入口分组统计与资源消耗

| 入口分类 | 严格通过 | 错空定位 | 正确空误判 | 错误入库 | 调用次数 | 总 Token | 平均端到端耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| C 语言图片 (2 组) | **2/2 (100%)** | **6/6 (100%)** | 0 | 0 | 2 | 24,366 | 17.51s |
| Python 图片 (2 组) | **2/2 (100%)** | **4/4 (100%)** | 0 | 0 | 3 | 36,504 | 22.52s |
| C 语言视频 (2 组) | **2/2 (100%)** | **4/4 (100%)** | 0 | 0 | 5 | 74,649 | 31.77s |
| Python 视频 (2 组) | **2/2 (100%)** | **3/3 (100%)** | 0 | 0 | 3 | 43,746 | 18.25s |
| **合计 (8 组)** | **8/8 (100%)** | **17/17 (100%)** | **0/23 (0%)** | **0/17 (0%)** | **13** | **179,265** | **22.51s** |

---

## 5. 隔离与安全核查结果

- **正式错题库**（`G:\VisionSoul\backend\storage\mistakes.sqlite3`）：
  - 测试前 SHA256：`ba52fbb32daa456dcd5c3a1d423e40878e0b125aab48c75e720a204a86be03ec`（`wal=False, shm=False`）
  - 测试后 SHA256：`ba52fbb32daa456dcd5c3a1d423e40878e0b125aab48c75e720a204a86be03ec`（`match=True, wal=False, shm=False`）
- **测试错题库逐条核查**（`G:\VisionSoul\benchmark_p219\storage\mistakes-test.sqlite3`）：共收录 **17 条**，逐条核对原答、空号与修改建议全部与标准答案和沙箱实测一致，无候选/未验证空混入，无重复污染。

---

## 6. 退化评估、剩余风险与冻结建议

- **与历史版本对比**：合并后 C 图片、Python 图片主链路零退化；视频主链路此前修复的 JSON 502、分号丢失误判、Python 缩进保真均未复发。
- **剩余问题分级**：
  - **P0**：无。
  - **P1**：视觉模型在长视频多空耦合题（如历史 `C02_A`）上仍存在固有概率波动，建议比赛演示优先使用稳定素材。
  - **P2**：部分单元测试依赖 `PYTHONPATH=tests` 才能跨模块导入测试辅助函数（如 `test_video`、`test_code_delivery`）。
- **冻结建议**：**建议冻结当前 `master`（`9b806e0`）并进入比赛收尾阶段**。

---

## 7. 原始证据路径

- 8 组多模态运行记录：[p219_8cases.json](file:///G:/VisionSoul/benchmark_p219/results/p219_8cases.json)
- 模型调用原始日志：[model_calls.jsonl](file:///G:/VisionSoul/benchmark_p219/logs/model_calls.jsonl)
- 隔离测试错题库：[mistakes-test.sqlite3](file:///G:/VisionSoul/benchmark_p219/storage/mistakes-test.sqlite3)
- 测试脚本：[start_p219_server.py](file:///G:/VisionSoul/benchmark_p219/scripts/start_p219_server.py)、[run_p219_8cases.py](file:///G:/VisionSoul/benchmark_p219/scripts/run_p219_8cases.py)
