"""Keep user-confirmed input evidence and deliberate edits separate from model guesses."""
import re


DELIMITER_NAMES = {
    "英文逗号": "逗号", "半角逗号": "逗号", "逗号": "逗号", "空白符": "空白",
    "空白": "空白", "空格": "空白", "换行": "换行", "制表符": "制表符",
    "分号": "分号", "竖线": "竖线",
}
_NAMES = "|".join(DELIMITER_NAMES)
_BEFORE = re.compile(rf"(?:以|按|用|使用)\s*(?P<value>{_NAMES})\s*(?:分隔|切分)")
_AFTER = re.compile(rf"(?:字段分隔符|输入分隔符|分隔符|分隔方式)(?:\s*(?:应为|应该是|改成|改为|换成|不是|是|为|[:：]))?\s*(?P<value>{_NAMES})")
_PLAIN = re.compile(rf"(?P<value>{_NAMES})\s*分隔")
_CORRECTION = re.compile(rf"(?:而是|实际(?:是|为)|更正为)\s*(?P<value>{_NAMES})(?:分隔)?(?=$|[。！？\s，])")
_COLUMN_LIST = re.compile(r"(?:输入|列|字段|顺序|每行|表头|读取)[^\n。；]{0,22}?[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)+")
_CSV_HEADER = re.compile(r"表头(?:为|是|固定|[:：])?\s*[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)+")
_SAMPLE = re.compile(r"(?:样例输入|示例输入|输入样例|样例行|输入示例)[:：\s]*")
_EDIT = re.compile(r"更正|纠正|实际(?:是|为)|应该(?:是|为)|有误|写错|修改|调整|改成|改为|改用|换成|不是|[改换]用")
_RULE_FIELDS = {
    "输入来源与字段": r"输入(?:格式|方式|来源|字段)|表头|字段(?:顺序|类型|名称|数量|列数)|标准输入|读取.{0,10}文件",
    "异常与边界规则": r"坏行|非法行|越界|空(?:值|行|输入)|范围|异常|下限|上限",
    "计算与统计口径": r"排序|优先级|统计|计算|公式|去重|阈值|封顶|门槛|精度",
    "输出格式要求": r"输出(?:文件|路径|格式)|写入文件",
}


def input_delimiter(text: str, *, short_answer: bool = False) -> str | None:
    if short_answer and (name := text.strip(" \t\r\n。！？")) in DELIMITER_NAMES:
        return DELIMITER_NAMES[name]
    if ("分隔" in text or short_answer) and (correction := _CORRECTION.search(text)):
        return DELIMITER_NAMES[correction["value"]]
    for part in reversed(re.split(r"[，。；;\n]", text)):
        if "输出" in part and "输入" not in part and not part.startswith(("字段分隔符", "输入分隔符")):
            continue
        matches = list(_AFTER.finditer(part)) or list(_BEFORE.finditer(part)) or list(_PLAIN.finditer(part))
        for match in reversed(matches):
            if not part[:match.start("value")].rstrip().endswith(("不是", "不用", "不按")):
                return DELIMITER_NAMES[match["value"]]
    return sample_delimiter(text)


def sample_delimiter(text: str) -> str | None:
    if sample := _SAMPLE.search(text):
        for line in text[sample.end():].strip().splitlines()[:4]:
            row = line.strip().strip(chr(96) + "\"“” ")
            if re.fullmatch(r"[\w.+-]+(?:,[\w.+-]+)+", row):
                return "逗号"
            if re.fullmatch(r"[\w.+-]+(?:[ \t]+[\w.+-]+)+", row):
                return "制表符" if "\t" in row and " " not in row else "空白"
    return "逗号" if _CSV_HEADER.search(text) else None


def needs_delimiter_confirmation(text: str) -> bool:
    declared, sample = input_delimiter(text), sample_delimiter(text)
    if declared and sample:
        return declared != sample and (declared, sample) != ("空白", "制表符")
    return bool(_COLUMN_LIST.search(text) and not declared)


def explicit_anchor_edits(message: str) -> set[str]:
    fields = set()
    for clause in re.split(r"[。；;，\n]", message):
        if not _EDIT.search(clause) or re.match(r"\s*(?:其余|其他|仍|保留|不要|不必)", clause):
            continue
        fields.update(field for field, pattern in _RULE_FIELDS.items() if re.search(pattern, clause))
    return fields


def revised_anchor(saved: dict, checklist: dict[str, str], edits: set[str]) -> dict[str, str]:
    if not saved:
        return checklist
    return {field: value if field in edits or field not in saved else saved[field]
            for field, value in checklist.items()}
