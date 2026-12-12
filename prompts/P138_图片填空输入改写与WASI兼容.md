# P138 图片填空输入改写与 WASI 兼容

2026-12-13。用户报告图 3 解析后仍因修正版改写输入而跳过归因，要求保留真实骨架差异拦截，兼容常见防御性输入写法，复验两套测试。

## 核对及实现

- 最近两份本地修正版分别使用 strlen 末尾判断和 while 去换行。内存对照只还原输入段为 gets 后，旧的逐词比较均不一致，新规则均接受，额外插入计数语句仍拒绝。未取得现场完整原始模型回复。
- `backend/app/services/photo_fill.py` 对固定大小 char 数组核对读取目标、容量、stdin、失败返回和局部去换行。允许参数不变且返回值数量匹配的 scanf 检查。保留初始化、条件、计数、输出和锚点校验。没有开放任意防御语句。
- 本机 WASI 单独编译 gets 调用报未声明函数。`backend/app/services/fill_analysis.py` 接收可选的 C 编译前处理函数，图片入口仅对可识别的固定 gets 语句使用限长 fgets 并去换行。处理只用于编译副本，保留复盘源码与行号并展示说明。超长输入、读入失败与旧函数的行为可能不同。
- `tests/test_fill_analysis.py` 增加图 3 和输入防御正反例。首次回归发生 Tk 对象跨线程回收异常，在两个窗口测试中增加主线程回收，保留原断言后重新执行两套测试。

## 验证

项目虚拟环境运行 `python -I -B -X utf8 -m unittest discover -s tests -p 'test_fill_analysis.py' -v`，32/32 通过，93.598 秒。换为 `test_chat_spaces.py` 后 34/34 通过，37.125 秒。

图 3 按描述构造无标注五空结构化回复，模板包含 gets，修正版为 fgets 加 while 去换行。真实 C WASI 验证 Abb、Ab 及含空格的 A bbc。四轮状态为 failed、mismatch、passed、passed，第 4、5 空均为 located。未重新识读原图。
