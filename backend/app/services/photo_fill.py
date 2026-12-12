"""Read photo fill evidence from the same model reply as the complete solution."""
from dataclasses import dataclass, field, replace
import json
import logging
import re
from time import perf_counter
from typing import Callable, Iterable
import tokenize
from io import StringIO

from app.core.config import Settings
from app.services.c_sandbox import run_c_sandbox
from app.services.fill_analysis import (
    Language, MAX_RUNS, TEMPLATE_TOKEN, analyze_fill, filled_source, marker_matches, run_summary, template_blanks,
)
from app.services.fill_review import evidence_text, whole_outline
from app.services.fill_presentation import ReviewSections, compact_review
from app.services.python_sandbox import PythonCheck, PythonTest, run_python_sandbox
from app.services.source_files import FENCE_BLOCK, TASK_CHECKLIST_LINE, parse_generated_code_or_infer


IMAGE_FILL_TASK = """本轮附有题目图片。若图片是 C 或 Python 代码填空题，仍按完整题规范交付正确源码、中文注释、自测和四段讲解，即使图片只有部分作答或完全空白。
先用当前精度读图，读清就直接交付，不主动要求高清。若普通完整题缺少会改变答案的题面字符，先写 [需确认题意]，再单独一行写 [需看清画面] 并指出具体位置，系统会按需复核一次；纯语义歧义不写画面标记。填空题的局部存疑仍只记入 uncertain，已读清的骨架、作答和整题解法照常输出，不因一空阻断整题。
先判断版面，再读代码。双栏或多栏题面按每栏从上到下分别读取，结合函数、缩进和原空号连接代码；不要把同一高度的左右两行拼成一行。学生手写作答与印刷骨架分开识读，0/O、1/l、负号、星号、&、< 与 <= 重点核对。保留非连续和乱序编号，不按视觉位置擅自重编号。局部读不清时仅将该空加入 uncertain，其余清晰作答继续保留。anchors 可加 region（例如左栏中部、右下手写作答区），便于只定位存疑处。anchors.line 如填写，应使用合并后完整代码的行号；页面或栏内的位置只写入 region。
转写与解题分开处理：先逐字转写骨架，空位外严禁补值、插入分号或改语句。例如 int count = /*[2]*/; 不可变成 int count = 0; /*[2]*/;。图中不完整的学生作答也保留原样。语法错误不等于识读不确定：能读清的 `0 +`、`i < / 3` 或 `*(p + / i)` 均原样放入 answers，不因语法不合法放入 uncertain。实际输出、退出码、试跑结论及错空数量由后端实测填写，不要在讲解里猜测或声称已运行。
保留原有 [题意核对] 的六个中文键，它是独立清单，不可混入填空字段。无输入题的「字段分隔符」写「无」，「输入样例结构」写「不适用」。在该清单后、文件名之前额外输出一行 [图片填空] 加另一份 JSON。只在图片是填空题时输出，普通完整题不要加此行。若同时上传了空白题图与另一张作答/错码图，也属于代码填空题，必须输出 [图片填空]，将题图骨架写入 template、将作答/错码图对应各空的填写内容写入 answers。示例：[图片填空]{"language":"c","template":"原始代码骨架，含 /*[1]*/ 和 /*[2]*/","answers":{"1":"图片中可确认的作答"},"uncertain":[2],"references":{"1":"参考片段","2":"参考片段"}}
template 尽量逐字保留空位外的原始代码、换行和缩进，用 JSON 转义换行；C 用 /*[编号]*/，Python 用 ___编号___。空位不可写在引号内：若题图空位位于字符串内部（如 printf("_____\n");），应将整个字符串参数设为该空位（如 printf(/*[5]*/);），并在 answers/references 中填写带引号的完整字符串（如 "\"相等\\n\""）。保留原有编号，无编号时按顺序编号。answers 只写图中能确认或用户明确补充的原作答，必须逐字照抄图片里的真实写法（包括写反的 < / >、写错的变量名 a / b、语法错误等），严禁把修正版或正确答案抄进 answers；空白用空对象，勿把题目印刷文字、猜测或参考片段当作作答。uncertain 只列需用户确认的编号（字迹或是否填过不清楚），不把明确空白列为存疑；不要为局部存疑停下整题。若用户补充或更正存疑空位，按最新作答重新交付和验证。references 写与本轮修正版一致、可直接代入骨架的最小片段；修正版须只替换空位并加注释，其他语句不改。骨架无法可靠恢复时也输出此标记，可把 template 留空，继续正常交付。已有可读题意就构造最小自测并给出预期，不声称你已实跑。
JSON 另加 version:2、visible_ids（图中全部空号）和 anchors。anchors 按空号记录从图片独立读到的该行原文，例如 "anchors":{"2":{"line":4,"text":"    int count = /*[2]*/;"}}。不要从修正版反推骨架。输出前核对图中编号、骨架与 anchors 一致，参考片段代入后与完整源码逐语句相同。"""
PHOTO_FILL_LINE = re.compile(r"^[ \t]*\[图片填空\][ \t]*[:：]?[ \t]*", re.M)
_SPACED_C_MARKER = re.compile(r"/\*\s*\[\s*([1-9]\d{0,2})\s*\]\s*\*/", re.ASCII)
_ALT_BLANK_MARKERS = (
    re.compile(r"/\*\s*(?:填空|空位?|第)?\s*[\[(（]?\s*([1-9]\d{0,2})\s*[\])）]?\s*空?\s*\*/"),
    re.compile(r"_{2,}\s*(?:填空|空位?|第)?\s*[\[(（]?\s*([1-9]\d{0,2})\s*[\])）]?\s*空?\s*_{2,}"),
    re.compile(r"_{3,}\s*(?:填空|空位?|第)?\s*[\[(（]\s*([1-9]\d{0,2})\s*[\])）]\s*空?"),
    re.compile(r"(?:填空|空位?|第)?\s*[\[(（]\s*([1-9]\d{0,2})\s*[\])）]\s*空?\s*_{3,}"),
)
_BARE_UNDERLINE = re.compile(r"(?<![A-Za-z0-9_])_{3,}(?![A-Za-z0-9_])")
_SLOT_KEY = re.compile(r"(?:填空|空位?|第|\[)?\s*([1-9][0-9]{0,2})\s*(?:空|\])?")
_FENCED_PHOTO_FILL = re.compile(r"^[ \t]*\[图片填空\][ \t]*[:：]?[ \t]*\r?\n[ \t]*```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*```[ \t]*\r?\n?", re.M | re.I)
_MISSING_FILL_SIGNAL = re.compile(
    r"(?://|#)\s*(?:填空|填|空位?)\s*[1-9]|填空题|补全程序|(?:题面|程序中)的?\s*\d+\s*个空|第\s*[1-9]\s*空"
)
logger = logging.getLogger(__name__)


def looks_like_missing_photo_fill(reply: str, message: str = "") -> bool:
    """判断讲解回复或提问是否明显指向代码填空题，但模型漏输出了 [图片填空]。"""
    return bool(_MISSING_FILL_SIGNAL.search(reply) or _MISSING_FILL_SIGNAL.search(message or ""))


def _normalize_blank_markers(text: str, language: Language) -> str:
    """将常见题图空位写法（如 /*(1)*/、/* 填空1 */、____(1)____、裸下划线等）规范为标准占位符。"""
    if language == "c":
        text = _SPACED_C_MARKER.sub(r"/*[\1]*/", text)
    if next(marker_matches(text, language), None):
        return text
    replacement = r"/*[\1]*/" if language == "c" else r"___\1___"
    for pattern in _ALT_BLANK_MARKERS:
        text = pattern.sub(replacement, text)
    if not next(marker_matches(text, language), None) and _BARE_UNDERLINE.search(text):
        counter = 0

        def _number_bare(_: re.Match) -> str:
            nonlocal counter
            counter += 1
            return f"/*[{counter}]*/" if language == "c" else f"___{counter}___"

        text = _BARE_UNDERLINE.sub(_number_bare, text)
    return text


def _lift_quoted_blanks(template: str, language: Language, data: dict) -> tuple[str, dict]:
    """当模型将空位写在字符串字面量内（如 printf("/*[5]*/\\n");）且该空号在答案/参考/visible_ids 中声明时，自动提升为整串空位。"""
    existing = {int(m[1] or m[2]) for m in marker_matches(template, language)}
    declared: set[int] = set()
    raw_ids = data.get("visible_ids")
    if isinstance(raw_ids, list):
        for n in raw_ids:
            if type(n) is int:
                declared.add(n)
            elif isinstance(n, str) and n.isdecimal():
                declared.add(int(n))
    for field_name in ("answers", "references"):
        mapping = data.get(field_name)
        if isinstance(mapping, dict):
            for raw_key in mapping:
                m = _SLOT_KEY.fullmatch(str(raw_key).strip())
                if m:
                    declared.add(int(m[1]))
    missing = declared - existing
    if not missing:
        return template, data

    marker_pat = re.compile(r"/\*\[([1-9]\d{0,2})\]\*/" if language == "c" else r"___([1-9]\d{0,2})___", re.ASCII)
    lifted: dict[int, tuple[str, str, str]] = {}

    def _replace_quoted(tok: re.Match) -> str:
        raw = tok[0]
        if len(raw) < 2 or raw[0] not in ('"', "'") or raw[-1] != raw[0]:
            return raw
        inner_matches = list(marker_pat.finditer(raw, 1, len(raw) - 1))
        if len(inner_matches) != 1:
            return raw
        slot = int(inner_matches[0][1])
        if slot not in missing:
            return raw
        quote = raw[0]
        prefix = raw[1:inner_matches[0].start()]
        suffix = raw[inner_matches[0].end():-1]
        lifted[slot] = (quote, prefix, suffix)
        return f"/*[{slot}]*/" if language == "c" else f"___{slot}___"

    new_template = TEMPLATE_TOKEN[language].sub(_replace_quoted, template)
    if not lifted:
        return template, data

    updated = dict(data)
    for field_name in ("answers", "references"):
        mapping = updated.get(field_name)
        if isinstance(mapping, dict):
            new_map = dict(mapping)
            for raw_key, val in mapping.items():
                m = _SLOT_KEY.fullmatch(str(raw_key).strip())
                if m and int(m[1]) in lifted and isinstance(val, str) and val.strip():
                    quote, prefix, suffix = lifted[int(m[1])]
                    stripped = val.strip()
                    if not (len(stripped) >= 2 and stripped[0] == quote and stripped[-1] == quote):
                        new_map[raw_key] = f"{quote}{prefix}{val}{suffix}{quote}"
            updated[field_name] = new_map
    anchors = updated.get("anchors")
    if isinstance(anchors, dict):
        new_anchors = {}
        for k, v in anchors.items():
            if isinstance(k, str) and k.isdecimal() and int(k) in lifted and isinstance(v, dict) and isinstance(v.get("text"), str):
                new_anchors[k] = {**v, "text": TEMPLATE_TOKEN[language].sub(_replace_quoted, v["text"])}
            else:
                new_anchors[k] = v
        updated["anchors"] = new_anchors
    return new_template, updated
MAX_TEMPLATE_LENGTH = 16_000
MAX_SNIPPET_LENGTH = 1_000


def blank_labels(numbers: Iterable[int]) -> str:
    return "、".join(f"[{number}]" for number in sorted(numbers))


@dataclass(frozen=True)
class PhotoFill:
    language: Language
    template: str
    answers: dict[int, str]
    uncertain: frozenset[int]
    references: dict[int, str]
    numbers: frozenset[int]
    problem: str | None = None
    regions: dict[int, str] = field(default_factory=dict)

    @property
    def missing(self) -> frozenset[int]:
        return self.numbers - self.answers.keys() - self.uncertain

    @property
    def notice(self) -> str:
        if self.problem:
            return "原答转写待核对：" + self.problem + " 整题解法继续验证。"
        positions = "、".join(f'[{number}]' + (f'（{self.regions[number]}）' if number in self.regions else '')
                             for number in sorted(self.uncertain))
        return f"请核对图片里的空位 {positions}。整题解法和自测继续。" if self.uncertain else ""


def source_tokens(source: str, language: Language):
    if language == "c":
        clean = TEMPLATE_TOKEN["c"].sub(lambda m: " " if m[0].startswith(("//", "/*")) else m[0], source)
        return re.findall(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|==|!=|<=|>=|\+\+|--|&&|\|\||<<|>>|\+=|-=|\S', clean)
    return [(token.type, token.string) for token in tokenize.generate_tokens(StringIO(source).readline)
            if token.type not in {tokenize.COMMENT, tokenize.NL, tokenize.ENDMARKER}]


def skeleton_problem(data: dict, fill: PhotoFill, doubts: set[int]) -> str | None:
    if data.get("version") == 2:
        raw_ids = data.get("visible_ids")
        ids = ([int(n) if isinstance(n, str) and n.isdecimal() else n for n in raw_ids]
               if isinstance(raw_ids, list) else None)
        if (not isinstance(ids, list) or any(type(number) is not int for number in ids)
                or len(ids) != len(fill.numbers) or set(ids) != fill.numbers):
            difference = set(ids or []) ^ fill.numbers if isinstance(ids, list) and all(type(n) is int for n in ids) else fill.numbers
            return "图中空号与骨架空号不一致，请核对 " + blank_labels(difference or fill.numbers) + "。"
        anchors = data.get("anchors")
        if not isinstance(anchors, dict):
            anchors = {}
        doubts.update(number for number in fill.numbers if str(number) not in anchors)
        lines = fill.template.splitlines()
        for blank in template_blanks(fill.template, fill.language):
            anchor = anchors.get(str(blank.id))
            text = anchor.get("text") if isinstance(anchor, dict) else None
            if isinstance(text, str):
                text = _normalize_blank_markers(text, fill.language)
            if not isinstance(text, str) or blank.id not in {int(match[1] or match[2]) for match in marker_matches(text, fill.language)}:
                doubts.add(blank.id)
                continue
            try:
                same = source_tokens(text.strip(), fill.language) == source_tokens(lines[blank.line - 1].strip(), fill.language)
            except (SyntaxError, tokenize.TokenError):
                same = text.strip() == lines[blank.line - 1].strip()
            if not same:
                doubts.add(blank.id)
    for blank in template_blanks(fill.template, fill.language):
        prefix = fill.template[:blank.start].rsplit("\n", 1)[-1]
        if fill.language == "c" and re.search(r"^\s*(?:int|long|float|double|char)\s+\w+\s*=[^;]+;\s*$", prefix):
            return f"空位 [{blank.id}] 前已出现完整赋值及分号，需核对是否把参考值插入了骨架。"
    return None


def parse_photo_fill(payload: str) -> PhotoFill:
    data = json.loads(payload, strict=False)
    if not isinstance(data, dict):
        raise ValueError("图片填空数据不是对象")
    language = data.get("language").strip().lower() if isinstance(data.get("language"), str) else None
    template = data.get("template")
    if language not in ("c", "python") or not isinstance(template, str) or len(template) > MAX_TEMPLATE_LENGTH:
        raise ValueError("图片填空的语言或题目骨架无效")
    template = _normalize_blank_markers(template.replace("\r\n", "\n").replace("\r", "\n"), language)
    template, data = _lift_quoted_blanks(template, language, data)
    numbers = frozenset(blank.id for blank in template_blanks(template, language))

    raw_uncertain = data.get("uncertain")
    if raw_uncertain is None:
        uncertain = []
    elif isinstance(raw_uncertain, list):
        uncertain = [int(n) if isinstance(n, str) and n.isdecimal() else n for n in raw_uncertain]
    else:
        raise ValueError("存疑编号与模板不符")
    if any(type(number) is not int or number not in numbers for number in uncertain):
        raise ValueError("存疑编号与模板不符")
    doubts = set(uncertain)

    def snippets(key: str) -> dict[int, str]:
        values = data.get(key, {})
        if values is None:
            values = {}
        if not isinstance(values, dict):
            raise ValueError("片段必须按空位编号提供")
        checked = {}
        for raw_key, value in values.items():
            key_text = str(raw_key).strip()
            key_match = _SLOT_KEY.fullmatch(key_text)
            if not key_match or int(key_match[1]) not in numbers:
                raise ValueError("片段编号与模板不符")
            slot = int(key_match[1])
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                value = str(value)
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_SNIPPET_LENGTH or next(marker_matches(value, language), None):
                if key == "answers":
                    doubts.add(slot)
                continue
            checked[slot] = value.replace("\r\n", "\n").replace("\r", "\n")
        return checked

    # A slot marked uncertain stays unconfirmed even if the model also suggested a reading.
    answers = {number: value for number, value in snippets("answers").items() if number not in doubts}
    anchors = data.get("anchors")
    regions = {int(key): value["region"][:60] for key, value in anchors.items()
               if isinstance(key, str) and key.isdecimal() and int(key) in numbers and isinstance(value, dict)
               and isinstance(value.get("region"), str)} if isinstance(anchors, dict) else {}
    fill = PhotoFill(language, template, answers, frozenset(doubts), snippets("references"), numbers, regions=regions)
    problem = skeleton_problem(data, fill, doubts)
    return replace(fill, answers={key: value for key, value in answers.items() if key not in doubts},
                   uncertain=frozenset(doubts), problem=problem)


UNREADABLE = "图片填空骨架未能可靠提取，原答未验证。整题解法和自测继续。"


def canonical_no_input_checklist(reply: str) -> str:
    """Normalize a declared, source-confirmed no-input checklist to its allowed form."""
    marker = TASK_CHECKLIST_LINE.search(reply)
    if not marker:
        return reply
    tail = reply[marker.end():]
    payload = tail.lstrip()
    try:
        fields, end = json.JSONDecoder().raw_decode(payload)
        filename, code = parse_generated_code_or_infer(reply)
    except ValueError:
        return reply
    if not isinstance(fields, dict):
        return reply
    declared = fields.get("输入来源与字段", "")
    structure = fields.get("输入样例结构", "")
    if (not isinstance(declared, str) or not isinstance(structure, str)
            or not re.search(r"无需|无输入|无外部|不需要|固定|内部", declared)
            or not re.search(r"无需|无输入|不需要|固定|不适用", structure)):
        return reply
    language = "c" if filename.endswith(".c") else "python"
    try:
        tokens = source_tokens(code, language)
    except (SyntaxError, tokenize.TokenError):
        return reply
    names = set(tokens if language == "c" else (value for kind, value in tokens if kind == tokenize.NAME))
    if names.intersection({"scanf", "getchar", "fgets", "gets", "stdin", "fopen", "input", "open", "read", "readline", "argv"}):
        return reply
    fields["字段分隔符"], fields["输入样例结构"] = "无", "不适用"
    start = marker.end() + len(tail) - len(payload)
    return reply[:start] + json.dumps(fields, ensure_ascii=False) + payload[end:]


def _strip_photo_fill_segments(text: str, metadata: list[str]) -> str:
    """提取非代码块区域中的 [图片填空] JSON（兼容冒号、换行与多行格式化 JSON）。"""
    decoder = json.JSONDecoder(strict=False)
    out = []
    pos = 0
    while (match := PHOTO_FILL_LINE.search(text, pos)) is not None:
        out.append(text[pos:match.start()])
        after = match.end()
        # 跳过标头后可能出现的换行与空白，尝试用 raw_decode 解析完整 JSON 对象。
        ws_end = after
        while ws_end < len(text) and text[ws_end] in " \t\r\n":
            ws_end += 1
        if ws_end < len(text) and text[ws_end] == "{":
            try:
                _, end = decoder.raw_decode(text, ws_end)
                metadata.append(text[ws_end:end])
                pos = end + (1 if end < len(text) and text[end] == "\n" else 0)
                continue
            except ValueError:
                pass
        line_end = text.find("\n", after)
        end = len(text) if line_end < 0 else line_end + 1
        metadata.append(text[after:end].strip())
        pos = end
    out.append(text[pos:])
    return "".join(out)


def extract_photo_fill(reply: str) -> tuple[str, PhotoFill | None, bool]:
    normalized = reply.replace("\r\n", "\n")
    metadata = []

    def _capture_fenced(match: re.Match) -> str:
        metadata.append(match[1].strip())
        return ""

    normalized = _FENCED_PHOTO_FILL.sub(_capture_fenced, normalized)
    start = 0
    prose = []
    for block in FENCE_BLOCK.finditer(normalized):
        prose.extend((_strip_photo_fill_segments(normalized[start:block.start()], metadata), block[0]))
        start = block.end()
    prose.append(_strip_photo_fill_segments(normalized[start:], metadata))
    cleaned = canonical_no_input_checklist("".join(prose)) if metadata else "".join(prose)
    if not metadata:
        return reply, None, False
    try:
        fill = parse_photo_fill(metadata[0]) if len(metadata) == 1 else None
        if len(metadata) != 1:
            logger.warning("图片填空解析失败 reason=multiple_blocks count=%d", len(metadata))
            print(f"[photo_fill] 图片填空解析失败 reason=multiple_blocks count={len(metadata)}", flush=True)
    except (ValueError, RecursionError) as exc:
        logger.warning("图片填空解析失败 reason=%s preview=%r", exc, metadata[0][:220])
        print(f"[photo_fill] 图片填空解析失败 reason={exc} preview={metadata[0][:220]!r}", flush=True)
        fill = None
    if fill and not fill.problem and fill.numbers <= fill.references.keys():
        try:
            _, code = parse_generated_code_or_infer(cleaned)
            reference_source, _ = filled_source(fill.template, template_blanks(fill.template, fill.language), fill.references)
            problem = ("参考片段代入后与修正版的骨架语句不一致。" if source_tokens(reference_source, fill.language) != source_tokens(code, fill.language) else None)
        except (ValueError, SyntaxError, tokenize.TokenError):
            problem = "参考片段无法还原为可核对的完整源码。"
        if problem:
            fill = replace(fill, problem=problem)
    notice = fill.notice if fill else UNREADABLE
    return f"{notice}\n\n{cleaned}" if notice else cleaned, fill, True


def pending_review(fill: PhotoFill | None) -> list[tuple[str, str]]:
    if fill is None:
        return [("题面待核对", UNREADABLE)]
    if fill.problem:
        return [("原答转写待核对", fill.notice)]
    if not fill.answers and not fill.uncertain:
        return [("待提供作答", "图片中的空位为空白。提交作答后，可在这里查看原答和错题讲解。")]
    return [("原答未验证", fill.notice or "本轮未取得可用于原答对照的沙箱试跑结果。")]


def trial_summary(label: str, check: PythonCheck, start: float, number: int = 1) -> dict:
    return {**run_summary(label, [], check, round((perf_counter() - start) * 1000)),
            "number": number, "syntax": check.status == "failed" and check.phase == "compile", "diagnostics": []}


def verify_photo_fill(settings: Settings, fill: PhotoFill, test: PythonTest,
                      run_corrected: Callable[[PythonTest], PythonCheck], task: str
                      ) -> tuple[PythonCheck, list[tuple[str, str]]]:
    if fill.problem or (not fill.answers and not fill.uncertain):
        return run_corrected(test), pending_review(fill)

    incomplete = fill.missing | fill.uncertain
    if incomplete:
        facts = []
        if fill.uncertain:
            facts.append(fill.notice)
        if fill.missing:
            facts.append(f"图片未填写空位 {blank_labels(fill.missing)}。")
        runs = []
        if fill.answers and incomplete <= fill.references.keys():
            values = {**fill.references, **fill.answers}
            source, _ = filled_source(fill.template, template_blanks(fill.template, fill.language), values)
            start = perf_counter()
            trial = (run_c_sandbox(settings, source, "c", test) if fill.language == "c"
                     else run_python_sandbox(settings, source, test))
            runs.append(trial_summary("暂定试跑（缺失空位由参考片段补齐）", trial, start))
            facts.append("使用可确认作答进行暂定试跑，原答整体未验证。暂定结果不用于判定未确认空位。")
        else:
            facts.append("未取得可运行的原答，原答未验证。")
        start = perf_counter()
        corrected = run_corrected(test)
        runs.append(trial_summary("修正版", corrected, start, len(runs) + 1))
        return corrected, [("原答待补齐或核对", "\n".join(facts)), ("实测试跑证据", evidence_text(runs))]

    analysis = analyze_fill(settings, fill.language, fill.template, fill.answers, fill.references, test, task,
                            max_runs=MAX_RUNS - 1)
    start = perf_counter()
    corrected = run_corrected(test)
    result = trial_summary("修正版（同一组用例）", corrected, start, len(analysis.report["runs"]) + 1)
    review = analysis.review.copy()
    heading, evidence = review[0]
    review[0] = (heading, "原答按图片及用户确认的作答组装。结论以本轮用例为限。\n\n"
                 + evidence + "\n\n" + evidence_text([result]))
    return corrected, ReviewSections(review, compact_review(analysis.report, analysis.source, fill.references, corrected=result))


def grounded_photo_reply(reply: str, review, check: PythonCheck | None) -> str:
    """Render result claims solely from the run record, including saved history."""
    try:
        filename, code = parse_generated_code_or_infer(reply)
    except ValueError:
        return "本轮未取得完整源码，原答和修正版的运行状态请查看沙箱记录。"
    blocks = list(FENCE_BLOCK.finditer(reply.replace("\r\n", "\n")))
    cases = next((block[0] for block in blocks if block["language"] == "visionsoul-cases"), "")
    metadata = "\n".join(line for line in FENCE_BLOCK.sub("", reply).splitlines()
                         if re.match(r"^\[(?:题意核对|需要数据文件|输出文件|逐行验收)(?:\]|[ :：])", line))
    language = "c" if filename.endswith(".c") else "python"
    view = getattr(review, "view", None)
    if view:
        facts = view["summary"]
        evidence = evidence_text([view["evidence"]["runs"][0], view["evidence"]["runs"][-1]])
        pitfalls = "\n".join(f'空位 [{card["id"]}]：{card["reason"]} 修改建议 `{card["answer"]}` → `{card["replacement"]}`。'
                              if card["replacement"] is not None else f'空位 [{card["id"]}]：{card["reason"]}' for card in view["cards"])
    else:
        facts = "\n".join(title + "。" + body for title, body in review) or "运行状态以本轮沙箱记录为准。"
        evidence = (evidence_text([trial_summary("修正版", check, perf_counter())]) if check else
                    "历史记录保留验证状态，本机输入与运行详情请查看当前沙箱窗口。")
        pitfalls = "先核对输入读取、循环范围与结果输出，存疑作答确认后再做逐空判断。"
    flow = whole_outline("", code)[1][1]
    notice = (review[0][1].splitlines()[0] + "\n\n") if review and not view else ""
    return (f'{notice}{metadata}\n[文件名: {filename}]\n```{language}\n{code.rstrip()}\n```\n{cases}\n'
            f'一、题意与整体思路\n本轮按下面的代码流程读取、处理并输出数据。\n{facts}\n\n'
            f'二、分代码块逐段精讲\n{flow}\n\n'
            f'三、样例执行过程推演\n以下为沙箱实测记录。\n{evidence}\n\n'
            f'四、初学者易错点拆解\n{pitfalls}')


def restored_photo_reply(reply: str, result: dict) -> str:
    review = result.get("fill_review")
    if not review:
        return reply
    if view := result.get("fill_review_view"):
        review = ReviewSections(review, view)
    check = PythonCheck.model_validate(result["python_check"]) if result.get("python_check") else None
    return grounded_photo_reply(reply, review, check)
