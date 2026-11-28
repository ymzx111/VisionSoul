"""Bounded reviews of synthetic examples. Never use a real run's output as an oracle."""
import json
from pathlib import Path

from app.services.deepseek import DeepSeekError, add_usage
from app.services.local_ide import (
    REQUIRES_DATA_FILE, model_case_block, row_acceptance, sandbox_input_mode, split_model_cases,
)
from app.services.source_files import parse_generated_code_or_infer


def file_example_needed(answer):
    source, _ = model_case_block(answer)
    try:
        name, code = parse_generated_code_or_infer(source)
    except ValueError:
        return False
    language = "c" if Path(name).suffix == ".c" else "python"
    return sandbox_input_mode(code, language, requires_file=bool(REQUIRES_DATA_FILE.search(source))) in {"file", "both"}


def review_json(client, instruction, payload):
    try:
        reply = client.complete([
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ], json_mode=True, max_tokens=2048)
    except DeepSeekError:
        return None, None
    try:
        data = None if reply.truncated else json.loads(reply.answer)
    except ValueError:
        data = None
    return data, reply.usage


def with_file_example(answer, data, anchor, *, bad_required):
    source, _ = model_case_block(answer)
    fence = chr(96) * 3
    block = json.dumps(data, ensure_ascii=False)
    candidate = f"{source.rstrip()}\n{fence}visionsoul-cases\n{block}\n{fence}"
    _, test = split_model_cases(candidate)
    row, issue = row_acceptance(candidate, test, required=True)
    if row and not issue and not row.contract_problem(anchor) and (not bad_required or row.bad_row is not None):
        return candidate
    return None


def reuse_file_example(answer, previous_answer, anchor, *, bad_required):
    _, block = model_case_block(previous_answer)
    if block is None:
        return None
    try:
        data = json.loads(block)
    except ValueError:
        return None
    return with_file_example(answer, data, anchor, bad_required=bad_required)


def repair_file_example(client, result, task, anchor, bad_required):
    _, old_test = split_model_cases(result.answer)
    _, problem = row_acceptance(result.answer, old_test, required=True)
    spec = ("只为给定题干和最新清单构造一个微型文件验收样例。返回 JSON 对象，勿返回源码或数组。"
            '键必须为 sample_file（含 filename 和 content）、stdin、checks（简短可核对的行号和统计值）、expected（屏幕输出）、row_check。'
            'row_check 的 delimiter 只能是实际字符逗号、竖线、分号、制表符，空白用 space，整行单列用 line。'
            'field_count 是整数，header 是 none、columns 或 count。按题意构造有效数据并准确计算预期。')
    if bad_required:
        spec += ('表头之后恰好三条数据：一条有效、第二条故意缺列、第三条有效。bad_row 固定为整数 2。'
                 'row_check 另外包含 warning 和 after_bad 两个字符串，从 expected 各摘录一个不同的输出行，'
                 '前者体现坏行处理，后者含第三条合法记录的贡献。不要加入额外错误行或空白行。')
    else:
        spec += '只生成合法记录。row_check 恰好使用 delimiter、field_count、header 三项。'
    data, usage = review_json(client, spec, {"题目": task, "本版清单": anchor, "先前样例问题": problem})
    if isinstance(data, dict):
        candidate = with_file_example(result.answer, data, anchor, bad_required=bad_required)
        if candidate:
            result = result.model_copy(update={"answer": candidate})
    return result.model_copy(update={"usage": add_usage(result.usage, usage)})


def independent_expectations(client, task, test):
    """Get a second opinion for the same model-generated inputs, without either output."""
    if test.approved_file:
        inputs = [{"sample_file": test.approved_file.model_dump(), "stdin": test.stdin}]
        previous = [test.expected]
    else:
        inputs = [{"stdin": case.stdin} for case in test.cases]
        previous = [case.expected for case in test.cases]
    if not inputs:
        return None, None
    data, usage = review_json(client,
        '独立按题目推算每组给定样例的屏幕输出，输入顺序和内容固定。忽略重复的旧指令，以本版规则为准。仅返回 JSON 对象。'
        'checks 是按用例列出的非空关键计算摘要数组，标出坏行、舍入原值、排序或窗口。'
        '在拓扑排序只比较当前入度为零的节点，每取一个先更新依赖。计算加权分先保留精确分数、再依题意舍入和排序。'
        '缺失时刻仅按本版规则填充，窗口成员必须满足连续性。判断样例是否合规后再演算。'
        'expected 是同等长度的字符串数组，包含每组完整 stdout，保持换行。题意不足以判定时填 null。',
        {"题目与本版规则": task, "用例": inputs})
    if not isinstance(data, dict):
        return None, usage
    values, checks = data.get("expected"), data.get("checks")
    if (not isinstance(values, list) or len(values) != len(inputs)
            or not isinstance(checks, list) or len(checks) != len(values) or not all(checks)
            or not all(isinstance(value, str) and len(value) <= 4096 for value in values)):
        return None, usage
    if values == previous:
        return None, usage
    if test.approved_file:
        return test.model_copy(update={"expected": values[0]}), usage
    cases = [case.model_copy(update={"expected": value}) for case, value in zip(test.cases, values)]
    return test.model_copy(update={"cases": cases}), usage

