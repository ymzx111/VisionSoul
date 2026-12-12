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


def extract_user_file_examples(texts: list[str]) -> list[dict]:
    """从用户原话中提取显式提供的文件验收样例 JSON 对象（不额外调用模型）。"""
    decoder = json.JSONDecoder()
    allowed = {"sample_file", "stdin", "expected", "row_check", "checks"}
    found = []
    for text in texts:
        if not text or '"sample_file"' not in text:
            continue
        pos = 0
        while (start := text.find("{", pos)) != -1:
            try:
                obj, end = decoder.raw_decode(text, start)
            except ValueError:
                pos = start + 1
                continue
            pos = end
            if isinstance(obj, dict) and {"sample_file", "row_check", "expected"} <= set(obj) and set(obj) <= allowed:
                found.append(obj)
    return found


def apply_user_file_example(answer: str, texts: list[str], anchor: dict, *, bad_required: bool) -> str | None:
    """优先采用本轮或已声明沿用的用户核对样例，并复用与交付一致的校验门槛。"""
    for data in extract_user_file_examples(texts):
        candidate = with_file_example(answer, data, anchor, bad_required=bad_required)
        if candidate:
            return candidate
    return None


def repair_file_example(client, result, task, anchor, bad_required):
    _, old_test = split_model_cases(result.answer)
    _, problem = row_acceptance(result.answer, old_test, required=True)
    spec = ("只为给定题干和最新清单构造一个微型文件验收样例。返回 JSON 对象，勿返回源码或数组。"
            '键必须为 sample_file（含 filename 和 content）、stdin、checks（简短可核对的行号和统计值）、expected（屏幕输出）、row_check。'
            'row_check 的 delimiter 只能是实际字符逗号、竖线、分号、制表符，空白用 space，整行单列用 line。'
            'field_count 是整数，header 是 none、columns 或 count。最新清单的阈值、排序、边界与输出位置覆盖旧题描述。逐条演算有效数据和预期。')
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
