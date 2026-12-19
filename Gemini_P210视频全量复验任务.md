# P210 视频基础链路全量真实复验

请由 Gemini 独立执行，只做验收。先阅读 AGENTS.md、P203～P209 记录和交接报告。保留当前分支及所有未提交内容。

## 1. 确认被测版本

在 G:\VisionSoul-worktrees\video-p207-p208 的 gemini/video-p207-p208 分支原地运行。基线 8e48efd 加 Codex 未提交的 P209，检查 git status、git diff 和 tools/audit_video_runs.py、prompts/P209*。确认 chat.py 有 video_explain，videos.py 有 _unverified_video_reply，记录实际 HEAD 和变更文件哈希。缺少 P209 时停止汇报。不要切分支、暂存、重置、清理、合并、推送或修改已有代码、测试、提示词和配置。

## 2. 隔离与素材

在本工作树 benchmark_video_fill/regression_p210/ 下新建测试驱动、日志、数据库、素材缓存及工作目录。参考 p207_p208/scripts 的隔离启动方式，使用空闲端口。允许只读复用 G:\VisionSoul 的虚拟环境、WASI 运行时、原始视频及历史数据。确认导入的 app 模块来自新工作树，MISTAKE_PROFILE=test，/api/chat/mistake-stats 显示空白测试库，聊天、角色、错题、图片、视频与代码目录均隔离。核对原工作区 backend/storage/mistakes.sqlite3 测试前后 SHA256 及 WAL 状态。不得修改正式库、.env 或输出密钥及个人数据。

原素材位于 G:\VisionSoul\benchmark_video_fill，读取 videos/manifest.json、videos/ 和 ground_truth/problems.json。核对原始20个MP4名称、时长和SHA256，先A组再B组。C与Python各10段，100空、40错空、60正确空。禁止改视频、输入标准答案、挑样本。

## 3. 真实执行

每段新会话、新请求ID，真实 POST /api/videos 及 /api/chat/messages，space=explain、video_id、空题外提示，项目原配置 DeepSeek 和 WASI。每段仅正式提交一次，共20次，不人工补测，不用缓存重放。保留12秒及以内高清首读、长视频低细节按需高清复核及现有内置重试。每题最多5次实际沙箱运行，含独立验证，复用另列。异常照实计入，持续网络错误、余额不足或隔离失效即停并保存进度。

按 P206 JSON 格式保留完整脱敏逐次记录和模型日志，包括 vid、pid、请求ID、HTTP、response、delta_calls、实际首读等级、复核及重试原因、时间、用量、原答和修正版沙箱证据、入库对应关系。核对实际计数，缺失用量标未知，失败不剔除。

## 4. 独立评分

运行 tools/audit_video_runs.py，参数依次为标准答案文件和本轮结果 JSON。每轮独立统计。工具只提供初筛，必须逐题对照原画面、学生原码与实际送入沙箱的源码，核对语言、全部编号、原答、缩进、空外语句、标号归属及参考边界。自动标出的差异逐项说明，纯格式等价可附证据人工确认，存疑不得算通过。禁止题号特判。额外候选单列。

严格通过要求 HTTP成功、语言和五空完整且原答保真、原答实际执行、有效修正版自测通过、located恰好覆盖真实错空、无误判、预算合规。候选及未验证不算定位。用标准答案动态求分母，分别计算错空召回、精确率和正确空误判。逐条查测试库核对题目、编号、原答、纠正值、去重及重复累计。不得拿修正版输出反推标准答案。

重点核查 PY01_A/B 的51、C05_A字符分类、C02_A关键词和循环边界、C03_A/B多空对照、C04_A/B相邻语句、PY03_A/B缩进保真、PY04_B参考恢复，以及高清复核退化时旧存疑答案是否被判错或入库。检查是否出现复合条件只算一半却标 local_verified。

## 5. 对比与交付

主对照为 G:\VisionSoul\benchmark_video_fill\regression_p206\results\regression_20runs.json 与同轮 logs/model_calls.jsonl，按统一标准重算。P206原报告10/20、24/40、484477 Token、平均处理19.40秒。P207、P208仅作定向参考，禁止混入20段基线。

给出逐题表、新增通过与退化清单，按C/Python、长短片分组。对比HTTP成功、五空完整、原答保真、严格通过、定位、误判、入库、调用次数、输入输出及总Token、每通过题成本、平均/中位/P90处理和端到端时间，并单列两轮均HTTP成功的配对结果。说明失败原因及证据，区分实测与推断。

建议冻结线为严格通过至少16/20、五空完整18/20、定位34/40、零误判零错入库、全部预算合规、正式库不变、无系统性故障。15/20且其余均达标可建议有条件冻结。单轮固定样本不能代表全场景。

在新工作树生成 Gemini_P210视频基础链路全量复验报告.md，按项目规范新增验收记录。交付脱敏 JSON、CSV、模型日志、沙箱证据、测试库及统计脚本路径。最终简述是否建议冻结、哪些问题还要修，交给 Codex 审核。不要修改业务代码或提交 Git。
