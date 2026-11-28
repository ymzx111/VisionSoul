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
_EDIT = re.compile(r"更正|纠正|实际(?:是|为)|应该(?:是|为)|有误|写错|修改|调整|改成|改为|改用|换成|不是|[改换]用|只(?:把|改|更正|反转|增加)|追加|切换|改写|替换|设置为")
_RULE_FIELDS = {
    "输入来源与字段": r"输入(?:格式|方式|来源|字段)|表头|字段(?:顺序|类型|名称|数量|列数)|标准输入|列数|(?<!第)(?<![一二三四五六七八九十0-9])[一二三四五六七八九十0-9]+列|授权.{0,16}读取|读取.{0,10}文件",
    "异常与边界规则": r"坏行|非法行|越界|空(?:值|行|输入)|缺失|补齐|缺口|范围|异常|下限|上限",
    "计算与统计口径": r"排序|优先级|统计|计算|公式|去重|阈值|封顶|门槛|精度|窗口|宽度|限额|人数上限|升序|降序|缺失时刻|补齐",
    "输出格式要求": r"输出|显示|屏幕|控制台|标签|标题|写入|写到|写进|写成|写至|\.txt",
}


# Keep both levels. In particular, a comma inside a list is not the record delimiter.
_DELIM_TOKEN = r"英文逗号|逗号|制表符|空白符?|空格|竖线|竖杠|竖线符|分号|[|,;]"
_MIXED_OUTER = re.compile(rf"外(?:层|部)(?:字段)?(?:分隔符)?[：:=为用按（(\s]*({_DELIM_TOKEN})")
_MIXED_INNER = re.compile(rf"内(?:层|部)(?:字段)?(?:分隔符)?[：:=为用按（(\s]*({_DELIM_TOKEN})")


def mixed_delimiters(text: str) -> tuple[str, str] | None:
    outer, inner = _MIXED_OUTER.search(text), _MIXED_INNER.search(text)
    if outer and inner:
        normalize = {"|": "竖线", ",": "逗号", ";": "分号", "竖杠": "竖线"}
        def name(match):
            token = match[1]
            return normalize.get(token, DELIMITER_NAMES.get(token, token))
        return name(outer), name(inner)
    return None


def input_delimiter(text: str, *, short_answer: bool = False) -> str | None:
    if mixed_delimiters(text) or "混合分隔" in text:
        return "混合"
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
    if declared == "混合":
        return False
    if declared and sample:
        return declared != sample and (declared, sample) != ("空白", "制表符")
    return bool(_COLUMN_LIST.search(text) and not declared)


def explicit_anchor_edits(message: str) -> set[str]:
    fields = set()
    for clause in re.split(r"[。；;\n]", message):
        if not _EDIT.search(clause) or re.match(r"\s*(?:其余|其他|仍|保留|不要|不必)", clause):
            continue
        active = re.split(r"[，,](?=其余|其他|保留|维持|沿用|原有|原输入|既有|仍)", clause)[0]
        fields.update(field for field, pattern in _RULE_FIELDS.items() if re.search(pattern, active))
        if re.search(r"排序|升序|降序", active):
            fields.add("输出格式要求")  # Old checklists often repeat ordering in the output field.
    return fields


_SORT_TERM = re.compile(r"(?P<key>[a-zA-Z_]\w*?|得分|分数|总和|求和|极差|起始时刻|姓名|人数|和)\s*(?:按|为|排序为)?\s*(?P<order>升序|降序)", re.ASCII | re.I)
_SORT_ALIAS = {"sum": "和", "总和": "和", "求和": "和", "score": "得分"}
_TXT = re.compile(r"[\w.-]+\.txt\b", re.I | re.ASCII)


def reconcile_sort(value: str, directions: dict[str, str]) -> str:
    def replace(match):
        key = match["key"].lower()
        direction = directions.get(_SORT_ALIAS.get(key, key))
        return match[0] if direction is None else match[0][:-2] + direction
    return _SORT_TERM.sub(replace, value)


def revised_anchor(saved: dict, checklist: dict[str, str], edits: set[str], message: str = "") -> dict[str, str]:
    if not saved:
        return checklist
    merged = {field: value if field in edits or field not in saved else saved[field]
              for field, value in checklist.items()}
    output = "输出格式要求"
    if output in edits and not re.search(r"控制台|屏幕|文件|写入|\.txt", message, re.I):
        previous_targets = set(_TXT.findall(saved.get(output, "")))
        if previous_targets != set(_TXT.findall(merged[output])):
            merged[output] = saved[output]
    if "计算与统计口径" in edits:
        directions = {}
        for term in _SORT_TERM.finditer(message):
            key = term["key"].lower()
            directions[_SORT_ALIAS.get(key, key)] = term["order"]
        for field in ("计算与统计口径", output):
            merged[field] = reconcile_sort(merged[field], directions)
    return merged
