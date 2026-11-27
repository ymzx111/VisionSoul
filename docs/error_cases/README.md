# VisionSoul 错题档案

这份档案保存从真实工作台自测提取的最小复现、预期和回归方法。题面与数据均为项目自编。每个条目记录现象、根因、修复和验证。

| 编号 | 回归关注点 |
| --- | --- |
| [T03](T03_输入分隔符.md) | 分隔符不明时追问，用户确认或更正后续接 |
| [T06](T06_自测预期与状态.md) | 同时到达的任务排序、等待时间推演与断言失败的状态 |
| [T07](T07_改码逐行验收.md) | 文件验收门槛续接，只有表头的文件可试跑 |

从项目根目录在 PowerShell 统一运行三项固定样例。T06 和 T07 使用本机已安装的 C 和 Python WASI 运行时。

```powershell
$env:PYTHONPATH = "$PWD\tests"
.\.venv\Scripts\python.exe -m unittest -v `
  test_chat.ChatTests.test_t03_delimiter_question_and_explicit_correction_update_anchor `
  test_c_sandbox.CSandboxTests.test_t06_mismatch_survives_a_later_waiting_case `
  test_chat.ChatTests.test_t07_file_gate_survives_followup_and_allows_header_only
```
