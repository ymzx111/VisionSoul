"""记录用户确认的输入证据和改码要求。"""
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
_EDIT = re.compile(r"更正|纠正|实际(?:是|为)|应该(?:是|为)|有误|写错|修改|调整|改成|改为|改用|换成|不是|[改换]用|只(?:把|改|更正|反转|增加)|追加|切换|改写|替换|设(?:置)?为")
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


_CALCULATION = "计算与统计口径"
_EDGE = "异常与边界规则"
_OUTPUT = "输出格式要求"
_SORT_TERM = re.compile(r"(?P<key>汇总净重|总净重|净重|分类字母|得分|分数|总和|求和|极差|起始时刻|姓名|人数|和|[a-zA-Z_]\w*)"
                        r"\s*(?:按|仍(?:按)?|为|排序为)?\s*(?:ASCII\s*)?(?P<order>升序|降序)", re.ASCII | re.I)
_SORT_ALIAS = {"sum": "和", "总和": "和", "求和": "和", "score": "分数", "得分": "分数",
               "kind": "分类字母", "总净重": "汇总净重", "净重": "汇总净重"}
_TXT = re.compile(r"[\w.-]+\.txt\b", re.I | re.ASCII)
_DESTINATION = re.compile(rf"(?:写入|写到|写进|写至|保存为|输出到)[^。；\n]{{0,45}}?(?P<name>{_TXT.pattern})", re.I)
_SCREEN_ONLY = re.compile(r"(?:控制台|屏幕)(?:上)?\s*(?:保留|(?:只|仅)输出)\s*([A-Z][A-Z0-9_]*)\s*行")
_APPEND_LINE = re.compile(r"(?:末尾|末行|最后)\s*(?:追加|增加|补充)\s*(?:一|1)行\s*([A-Z][A-Z0-9_]*)\b")
_LABEL_EDIT = re.compile(r"\b([A-Z][A-Z0-9_]*)\s*(?:改成|改为|换成|替换为)\s*([A-Z][A-Z0-9_]*)\b", re.ASCII)
_WIDTH_EDIT = re.compile(r"窗口(?:的)?(?:宽度|大小).{0,16}?(?:改成|改为|设为|调整为)\s*([0-9一二两三四五六七八九十]+)")
_WIDTH = re.compile(r"(窗口(?:的)?(?:宽度|大小)\s*(?:为|是|=)?\s*|(?:恰含|恰好包含)\s*)([0-9一二两三四五六七八九十]+)")
_GAP = re.compile(r"(?:缺(?:失)?(?:的)?时刻|缺口|断档)(?:会|时)?(?:切断|中断|断开)窗口")
_GENERAL_QUOTA = re.compile(r"(?:各组|每组)(?:录取人数)?(?:的)?(?:限额|上限|限)?\s*(?:为|是)?\s*(\d+)\s*人")
_GROUP_QUOTA = re.compile(r"(?P<group>[A-Za-z]+|[甲乙丙丁])\s*组\s*(?:录取人数)?(?:的)?(?:限额|人数上限|上限|容量)?"
                          r"\s*(?:从\s*\d+\s*人?)?\s*(?:改(?:为|成)|仍为|为|是|=)?\s*(?P<size>\d+)\s*人?")
_NO_OUTPUT_FILE = re.compile(r"[，,、]?不(?:生成|写入)文件")
_SCREEN_THEN_DETAILS = re.compile(r"((?:控制台|屏幕)[^，。；]*?)[，,]\s*再(?=逐行|按|输出明细)")
_THRESHOLD_SUBJECT = re.compile(r"耗时|净重|分数|得分")
_RETAIN = re.compile(r"^\s*(?:其余|其他|仍|保留|不要|不必)")


def _sort_key(term: re.Match) -> str:
    key = term["key"].lower()
    return _SORT_ALIAS.get(key, key)


def reconcile_sort(value: str, directions: dict[str, str]) -> str:
    def replace(match):
        direction = directions.get(_sort_key(match))
        return match[0] if direction is None else match[0][:-2] + direction
    return _SORT_TERM.sub(replace, value)


def _rule_parts(value: str) -> list[str]:
    return re.split(r"(?=；修订（)", value)


def _with_rule(value: str, rule: str, text: str) -> str:
    """保留未点名的约束，同一事项以最近的明确修订为准。"""
    marker = f"；修订（{rule}）："
    return "".join(part for part in _rule_parts(value) if not part.startswith(marker)) + marker + text


def _current_sort(value: str) -> list[str]:
    parts = _rule_parts(value)
    rule = next((part for part in reversed(parts[1:]) if part.startswith("；修订（排序优先级）：")), parts[0])
    return list(dict.fromkeys(_sort_key(term) for term in _SORT_TERM.finditer(rule)))


def anchor_updates(saved: dict[str, str], message: str) -> dict[str, str]:
    """从用户原话提取可直接采纳的修订，模糊调整仍交给题意核对。"""
    updates = {}

    def value(field):
        return updates.get(field, saved.get(field, ""))

    def record(field, rule, clause, old=None):
        prior = value(field)
        updates[field] = _with_rule(old.sub("", prior) if old else prior, rule, clause)

    clauses = [part.strip() for part in re.split(r"[。；\n]", message) if part.strip()]
    if not saved or not any(_EDIT.search(part) and not _RETAIN.match(part) for part in clauses):
        return updates

    for clause in clauses:
        if _RETAIN.match(clause):
            continue
        active = re.split(r"[，,](?=\s*(?:其余|其他|保留|维持|沿用|原有|原输入|既有|仍))", clause)[0]
        if _DESTINATION.search(active):
            # 输出位置和尾行要求独立更新，后续追加尾行时继续使用原文件名。
            screen = next((part for part in clauses if _SCREEN_ONLY.search(part)), "")
            change = "，".join(part for part in (screen if screen != active else "", active) if part)
            if screen:
                updates[_OUTPUT] = _SCREEN_THEN_DETAILS.sub(r"\1。明细", value(_OUTPUT))
            record(_OUTPUT, "输出位置", change, _NO_OUTPUT_FILE)
        if (append := _APPEND_LINE.search(active)) and _TXT.search(active):
            record(_OUTPUT, "文件尾行 " + append[1], active)
        if (label := _LABEL_EDIT.search(active)) and re.search(r"输出|标签", active):
            old, new = label.groups()
            current = value(_OUTPUT)
            replaced = re.sub(rf"\b{re.escape(old)}\b", new, current, flags=re.ASCII)
            if replaced != current or not re.search(rf"\b{re.escape(new)}\b", current, flags=re.ASCII):
                updates[_OUTPUT] = replaced if replaced != current else _with_rule(current, "输出标签 " + new, active)
            else:
                updates[_OUTPUT] = current
        if not _EDIT.search(active):
            if "纳入口径" in value(_CALCULATION) and re.search(r"去重.{0,24}先做|未纳入.{0,24}不计", active):
                record(_CALCULATION, "纳入与校验顺序", active)
            continue
        if width := _WIDTH_EDIT.search(active):
            for field in (_CALCULATION, _EDGE, _OUTPUT):
                prior = value(field)
                if _WIDTH.search(prior):
                    updates[field] = _WIDTH.sub(lambda match: match[1] + width[1], prior)
                elif field == _CALCULATION:
                    record(field, "窗口宽度", active)
        if re.search(r"缺失(?:的)?时刻|缺口|断档", active) and re.search(r"补(?:齐|零|0)|(?:value\s*=\s*0)", active):
            for field in (_EDGE, _CALCULATION):
                record(field, "缺失时刻", active, _GAP)
        if re.search(r"限额|人数上限|组.{0,10}(?:上限|容量)", active) and re.search(r"改(?:为|成).{0,8}\d", active):
            groups = list(_GROUP_QUOTA.finditer(active))
            if groups:
                # 逐组更新，旧的统一名额只适用于未点名的组。
                updates[_CALCULATION] = _GENERAL_QUOTA.sub(r"未单独指定的组限额\1人", value(_CALCULATION))
                for group in groups:
                    name, size = group["group"], group["size"]
                    record(_CALCULATION, "分组名额 " + name, f"{name} 组限额 {size} 人")
            else:
                record(_CALCULATION, "分组名额", active)
        order = {_sort_key(term): term["order"] for term in _SORT_TERM.finditer(active)}
        if order:
            existing = _current_sort(value(_CALCULATION))
            priority_changed = list(order) != [key for key in existing if key in order]
            if existing and "主排序" in active:
                priority_changed |= next(iter(order)) != existing[0]
            for field in (_CALCULATION, _OUTPUT):
                prior = value(field)
                reconciled = reconcile_sort(prior, order)
                if priority_changed and (field == _CALCULATION or _SORT_TERM.search(prior)):
                    reconciled = _with_rule(reconciled, "排序优先级", active)
                if reconciled != prior or field == _CALCULATION:
                    updates[field] = reconciled
        elif re.search(r"(?:排序|并列|同分).*(?:升序|降序|优先)", active):
            record(_CALCULATION, "排序优先级", active)
        if re.search(r"(?:门槛|阈值|纳入口径).*\d", active):
            if subject := _THRESHOLD_SUBJECT.search(active):
                old = re.compile(rf"{subject[0]}\s*(?:至少|大于等于|不低于|≥|>=)\s*\d+\s*(?:毫秒|ms|克|分)?")
            else:
                old = None
            record(_CALCULATION, "纳入口径", active, old)
        elif re.search(r"(?:精度|小数|四舍五入|取整)", active) and re.search(r"[0-9一二三四五六七八九十]+\s*位|四舍五入|取整", active):
            record(_OUTPUT if re.search(r"明细|显示|输出", active) else _CALCULATION, "精度", active)
        elif re.search(r"(?:计算|公式|统计)(?:规则|口径|方式|方法)?\s*(?:改为|改成|调整为|更正为)\s*\S", active):
            record(_CALCULATION, "计算方法", active)
    return updates


def output_requirements(anchor: dict[str, str]) -> tuple[str | None, str | None, str | None]:
    """读取用户明确指定的文件名、唯一屏幕行和文件尾行。"""
    filename = screen_label = tail_label = None
    for part in _rule_parts(anchor.get(_OUTPUT, ""))[1:]:
        if part.startswith("；修订（输出位置）：") and (destination := _DESTINATION.search(part)):
            filename = destination["name"]
            screen = _SCREEN_ONLY.search(part)
            screen_label = screen[1] if screen else None
            tail_label = None
        if part.startswith("；修订（文件尾行 ") and (append := _APPEND_LINE.search(part)):
            if target := _TXT.search(part):
                filename = filename or target[0]
            if filename and filename in _TXT.findall(part):
                tail_label = append[1]
    return filename, screen_label, tail_label


def revised_anchor(saved: dict[str, str], checklist: dict[str, str], edits: set[str], message: str = "",
                   *, updates: dict[str, str] | None = None) -> dict[str, str]:
    """仅允许模型补充用户尚未明确写入的改动。"""
    if not saved:
        return checklist
    merged = {field: value if field not in saved or (field in edits and "；修订（" not in saved[field]) else saved[field]
              for field, value in checklist.items()}
    if _OUTPUT in edits and not re.search(r"控制台|屏幕|文件|写入|\.txt", message, re.I):
        previous_targets = set(_TXT.findall(saved.get(_OUTPUT, "")))
        if previous_targets != set(_TXT.findall(merged[_OUTPUT])):
            merged[_OUTPUT] = saved[_OUTPUT]
    return {**merged, **(anchor_updates(saved, message) if updates is None else updates)}
