"""短视频保存、隔离抽帧和一次请求分析；成功结果按视频与配置缓存。"""
import base64
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings
from app.core.video_policy import MAX_DETAIL_FRAMES, MAX_EVIDENCE_FRAMES, MAX_SAMPLES, PIPELINE_VERSION, LEGACY_PIPELINE, LEGACY_HALF_PIPELINE, SHORT_VIDEO_SECONDS
from app.core.persona import PERSONA_CORE, load_persona
from app.services.deepseek import (
    CodeOutputTruncated, DeepSeekClient, DeepSeekError, ModelReply, TokenUsage, add_usage, check_code_output, has_api_key,
)
from app.services.source_files import parse_generated_code_or_infer, parse_task_checklist
from app.services.video_comparison import Comparison, DETAIL_VERSION, compact_times
from app.services.video_selection import select_from_directory
from app.services.video_details import detail_path, adjustment_path, adjusted_path
from app.services.video_focus import focus_path
from app.services.audio_evidence import AudioTranscript, AudioLink, AUDIO_VERSION, MAX_AUDIO_LINKS, audio_prompt, validate_links, normalize_model_links, add_time_citations, current_context
from app.services.audio_corrections import read_audio, save_correction, CorrectionError
from app.services.sound_clues import measure_sound, sound_prompt
from app.services.transcript_quality import transcript_warnings, trusted_transcript
from app.services.video_debug import CodeDebugReport, debug_reply
from app.services.video_tasks import AUTO_VIDEO_TASK, task_prompt
from app.services.sample_review import file_example_needed
from app.services.local_ide import (
    CODE_DELIVERY_TASK, CODE_EXPLANATION_TASK, INPUT_SAMPLE_RETRY, has_source_and_sample, incomplete_code_reply,
    explanation_delivery_problem, explanation_retry, missing_input_sample,
)
from app.services.video_reading import (
    AUTO_REVIEW_VERSION, DetailSelection, FrameAdjustment, INLINE_DATA_TASK, READ_AGAIN, READING_TASK, SCREEN_RULES_TASK,
    SHORT_VIDEO_TASK, VISUAL_REVIEW_TASK, VISUAL_REREAD_TASK,
    parse_focus_range, points_to_visible_task, review_interval, review_intervals, valid_focus_range, visual_clarification,
    visual_review_request, wants_text_detail,
)
from app.services.video_result import decode_video_result, result_failure, sanitize_video_result

logger = logging.getLogger(__name__)
VIDEO_TASK = (Path(__file__).resolve().parents[1] / "prompts" / "video.md").read_text(encoding="utf-8").strip()
VIDEO_PROMPT = PERSONA_CORE + "\n\n" + VIDEO_TASK
COMPARISON_TASK = (Path(__file__).resolve().parents[1] / "prompts" / "video_comparison.md").read_text(encoding="utf-8").strip()
AUDIO_TASK = (Path(__file__).resolve().parents[1] / "prompts" / "audio.md").read_text(encoding="utf-8").strip()
UPLOAD_LOCK = threading.Lock()
ANALYSIS_LOCK = threading.Lock()
VIDEO_FILL_TASK = """
本轮已启用图片填空约定，视频中的 C/Python 行尾标号题属于完整交付，禁止以 [讲解不适用] 退回。结构化 fill 放根对象。
录屏讲解：按时间、缩进和相邻帧重叠内容拼成一道题，重复行只保留一次。按注释确定目标，不要用错误代码推测题意。
视频根对象使用 observations、summary、reply，保留需要的音频依据，不写 comparison。只有填空题另加根字段 fill（对象，不是字符串），
含 language(c/python)、visible_ids（实见编号数字数组）、references、uncertain。先在 observations 逐空记录画面原文，格式为 空1原答：`片段`，frame_index 指向最清晰的画面。不根据错空数猜测，不用修正版补原答。
已作答的行尾单号题使用 raw_source，按滚动顺序拼接学生原程序，逐行保留原始缩进、错误代码和行尾编号，重复帧不要重复抄行。观察记录和 references 都用对应整行代码（不含编号注释）。空白、行内挖空、同行多空用 template 和 answers。uncertain 仅列读不清的编号。
视频讲解的题意核对六个中文字段放在根对象 checklist 中，由系统生成 [题意核对] 行。reply 输出文件名、完整修正版源码、自测和四段讲解，不要在 reply 嵌入 fill 或清单。
修正版须修正空外错误。自测包含所有提示和换行，使用含零、正负混合且统计数不对称的合法样例，按题意独立计算预期。
"""
MAX_CODE_REPLY_CHARS = 32_000


@contextmanager
def upload_workspace(root: Path):
    # Windows Python 3.13 的 TemporaryDirectory 使用 0700，持久化重命名后仍保留
    # 创建者专用 ACL。普通 mkdir 继承项目目录访问规则，适合后续进程读取。
    directory = (root / (".upload-" + uuid4().hex)).resolve()
    if directory.parent != root:
        raise VideoError("视频存储位置异常。", 500)
    directory.mkdir()
    try:
        yield directory
    finally:
        # 重命名成功后源目录已不存在；只清理本次、项目视频根目录内的临时目录。
        if directory.exists():
            if directory.resolve().parent != root or not directory.name.startswith(".upload-"):
                raise VideoError("视频临时目录位置异常，未清理。", 500)
            shutil.rmtree(directory)


class VideoError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


class SampleFrame(BaseModel):
    index: int = Field(ge=0, le=MAX_SAMPLES-1, title="采样编号")
    time_seconds: float = Field(ge=0, le=30, title="采样时间")
    seen_at: list[float] = Field(min_length=1, max_length=MAX_SAMPLES, title="相同画面的采样时间")
    url: str = Field(title="截图地址")
    clarity: float | None = Field(default=None, ge=0, le=255, title="本地清晰度排序值")
    detail_url: str | None = Field(default=None, title="较清晰的采样图地址")


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    frame_index: int = Field(ge=0, lt=MAX_EVIDENCE_FRAMES, title="依据画面编号")
    keywords: list[str] = Field(min_length=1, max_length=4, title="主要事物")
    description: str = Field(min_length=1, max_length=120, title="画面描述")
    uncertain: bool = Field(default=True, title="是否待确认；模型省略时保守标记")


class VideoEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    observations: list[Observation] = Field(max_length=64, title="观察记录；没有可靠可见事实时可为空")
    summary: str = Field(min_length=1, max_length=240, title="视频概述")
    comparison: Comparison | None = Field(default=None, title="多视角辨识与候选比对")
    audio_links: list[AudioLink] = Field(default_factory=list, max_length=MAX_AUDIO_LINKS, title="音画依据关系（模型判断）")
    evidence_notes: list[str] = Field(default_factory=list, max_length=8, title="依据处理说明")
    code_debug: CodeDebugReport | None = None
    detail_selection: DetailSelection | None = None


class VideoContent(VideoEvidence):
    reply: str = Field(min_length=1, max_length=MAX_CODE_REPLY_CHARS, title="分析回复，允许必要说明和代码")


class VideoAnswer(VideoContent):
    reply: str = Field(min_length=1, max_length=MAX_CODE_REPLY_CHARS + 400, title="模型回应及服务端按需附加的原始时间依据")
    video_id: str = Field(title="视频编号")
    model: str = Field(title="使用模型")
    usage: TokenUsage | None = Field(default=None, title="原分析用量")
    cached: bool = Field(default=False, title="是否复用结果")
    audio_revision: int = Field(default=0, ge=0)


class VideoInfo(BaseModel):
    video_id: str = Field(title="视频编号")
    duration_seconds: float = Field(gt=0, le=30, title="视频时长")
    width: int = Field(gt=0, title="画面宽度")
    height: int = Field(gt=0, title="画面高度")
    sample_interval_seconds: float = Field(ge=0, title="目标采样间隔")
    sample_count: int = Field(ge=1, le=MAX_SAMPLES, title="采样次数")
    frames: list[SampleFrame] = Field(min_length=1, max_length=MAX_SAMPLES, title="去重后的画面")
    sampling_policy: str = Field(default="one_second",title="采样策略")
    audio: AudioTranscript = Field(default_factory=AudioTranscript, title="本机对白转写")
    audio_revision: int = Field(default=0, ge=0)
    audio_warnings: list[dict] = Field(default_factory=list, max_length=64)
    video_url: str = Field(title="播放地址")
    sound_clues: dict | None = None
    result: VideoAnswer | None = Field(default=None, title="已有分析结果")


def video_directory(video_id: str, settings: Settings) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", video_id):
        raise VideoError("视频不存在，请重新上传。", 404)
    root = settings.video_storage_dir.resolve()
    directory = (root / video_id).resolve()
    if directory.parent != root or not (directory / "manifest.json").is_file():
        raise VideoError("视频不存在，请重新上传。", 404)
    return directory


_OBSERVED_SLOT = re.compile(
    r"(?:填)?空(?:位|题)?\s*\[?(\d{1,3})\]?\s*"
    r"(?:原答\s*[:：]?\s*|(?:条件|[\u4e00-\u9fff]{1,8}处|填写|作答)?(?:为|是|[:：])\s*(?=`))"
    r"(?:`([^`\n]+)`|([^，；。\n]+?)(?=[，；。\n]|$))"
)


def _video_checklist(reply, checklist, *, fill_delivery=False):
    """Serialize structured video metadata locally; preserve legacy inline replies."""
    from app.services.source_files import TASK_CHECKLIST_LINE, validate_task_checklist
    if fill_delivery and checklist is None:
        # A single validated header sometimes lands just inside the C fence.
        embedded = re.search(r"(?m)^(\x60{3}c[ \t]*\n)(\[题意核对\][^\n]+)\n(?=\s*#include)", reply)
        if embedded and reply.count("[题意核对]") == 1 and parse_task_checklist(embedded[2]):
            return embedded[2] + "\n" + reply[:embedded.start(2)] + reply[embedded.end():]
    if not isinstance(checklist, dict):
        return reply
    delimiter = checklist.get("字段分隔符")
    if delimiter in ("空格", "空白符"):
        checklist = {**checklist, "字段分隔符": "空白"}
    elif delimiter == "不适用" and re.search(r"一行字符串|单个字符串", str(checklist.get("输入来源与字段"))):
        checklist = {**checklist, "字段分隔符": "无"}
    if isinstance(delimiter, str) and (annotated := re.fullmatch(
            r"(空白|换行|无)\s*[（(](?:单行|整行|逐行)(?:读取|转换|输入)[）)]", delimiter)):
        checklist = {**checklist, "字段分隔符": annotated[1]}
    line = "[题意核对]" + json.dumps(checklist, ensure_ascii=False)
    try:
        fields = validate_task_checklist(line)
    except ValueError:
        return reply
    if TASK_CHECKLIST_LINE.search(reply.partition("```")[0]):
        existing = parse_task_checklist(reply)
        if existing and existing != fields:
            # Only the root object is contractual for fill videos. Check
            # machine-readable constraints before dropping redundant prose.
            def constraints(data):
                return (data["字段分隔符"], re.findall(r"\d+|[<>=!+*/%-]+|升序|降序|逆序|正序|最大|最小",
                        data["计算与统计口径"] + " " + data["输出格式要求"]))

            if (fill_delivery and reply.startswith("[题意核对]") and parse_task_checklist(reply.splitlines()[0])
                    and constraints(existing) == constraints(fields)):
                return line + "\n" + reply.partition("\n")[2]
            raise ValueError("视频题意清单不一致")
        head, _, rest = reply.partition("\n")
        if not existing and TASK_CHECKLIST_LINE.match(head) and rest.lstrip().startswith("[文件名"):
            return line + "\n" + rest
        return reply
    return line + "\n" + reply


def _recover_video_followup(reply, fill):
    """Recover a mislabeled first delivery only with a complete and independently checkable example."""
    from app.services.photo_cases import video_divisor
    from app.services.photo_fill import parse_photo_fill, template_blanks, filled_source

    if "[需确认题意]" in reply or "[需看清画面" in reply or "[讲解追问]" not in reply or "```" in reply or fill.get("language") != "c":
        return reply
    anchor = parse_task_checklist(reply)
    k = video_divisor(anchor)
    rule = str((anchor or {}).get("计算与统计口径", ""))
    sample = re.search(r"输入\s*`(\d{1,2})`和`(-?\d+(?: +-?\d+)+)`", reply)
    if not k or not sample or not all(t in rule for t in ("平均", "最大", "奇偶")):
        return reply
    nums = sample[2].split()
    if not 2 <= len(nums) == int(sample[1]) <= 50 or any(len(x)>7 for x in nums):
        return reply
    n, values = len(nums), list(map(int, nums))
    try:
        draft = parse_photo_fill(json.dumps(fill), video=True)
        if (draft.problem or draft.uncertain or not draft.answers or draft.missing
                or draft.numbers != draft.references.keys()):
            return reply
        code, _ = filled_source(draft.template, template_blanks(draft.template, "c"), draft.references)
    except (ValueError, RecursionError):
        return reply
    # Read only output labels from the program. Compute all values from input.
    formats = re.findall(r'\bprintf\s*\(\s*"([^"]*)"', code)
    if len(formats) != 7 or not all(x in formats[i] for i,x in enumerate(
            ("输入", "输入", f"被{k}整除", "平均", "最大", "偶数", "奇数"))):
        return reply
    if [re.findall(r"%[^%]*?[a-zA-Z]", fmt) for fmt in formats] != [
            [], ["%d"], ["%d"], ["%.2f"], ["%d"], ["%d"], ["%d"]]:
        return reply
    count = sum(x % k == 0 for x in values)
    expected = "".join([formats[0], formats[1].replace("%d",str(n)),
                        formats[2].replace("%d",str(count)),
                        formats[3].replace("%.2f",f"{sum(values)/n:.2f}"),
                        formats[4].replace("%d",str(max(values))),
                        formats[5+n%2].replace("%d",str(n))]).replace("\\n","\n")
    cases = json.dumps([dict(name="本机核算", stdin=sample[1]+"\n"+sample[2]+"\n", expected=expected)], ensure_ascii=False)
    code = (f"// 余数为零才计入{k}的倍数，计算平均值时先转浮点数，避免丢掉小数。\n" + code)
    header = reply.split("[讲解追问]",1)[0].strip()
    explanation = reply.split("[讲解追问]",1)[1].strip()
    explanation = re.sub(r"(?ms)^三、[^\n]*\n.*?(?=^四、)",
        f"三、样例执行过程推演\n输入 {sample[2]}，总和为 {sum(values)}，可整除个数为 {count}，"
        f"平均值为 {sum(values)/n:.2f}，最大值为 {max(values)}。\n\n", explanation)
    return f"{header}\n[文件名: main.c]\n```c\n{code.rstrip()}\n```\n```visionsoul-cases\n{cases}\n```\n\n{explanation}"


def _video_raw_answers(fill):
    """Expose the photo parser's original lines to video cross-frame checks."""
    from app.services.photo_fill import parse_photo_fill

    # Python already checks indentation against frames before extracting answers.
    if fill.get("language") != "c":
        return fill
    raw = fill.get("raw_source")
    if isinstance(raw, list) and all(isinstance(line, str) for line in raw):
        raw = "\n".join(raw)
    if not isinstance(raw, str) or not raw or fill.get("answers") or fill.get("template"):
        return fill
    fill = dict(fill, raw_source=raw)
    try:
        draft = parse_photo_fill(json.dumps(fill, ensure_ascii=False), video=True)
    except (ValueError, RecursionError):
        return fill
    if draft.problem or not draft.answers:
        return fill
    return dict(fill, answers={str(n): text for n, text in draft.answers.items()})


def _video_slot_check(fill, observations, prior=None, previous=None):
    """Only flag conflicts. Never use a proposed fix or explanation as a transcription."""
    answers = fill.get("answers")
    if not isinstance(answers, dict) or not isinstance(fill.get("uncertain", []), list):
        return fill, set()

    def key(value):
        if fill.get("language") == "python":
            from app.services.photo_fill import _END_LABEL
            if tag := _END_LABEL.search(value):
                value = value[:tag.start()]
        value = value.strip().removesuffix(";").strip()
        if match := re.fullmatch(r"if\s*\((.*)\)", value):
            value = match[1]
        return re.sub(r"\s+", "", value) if not re.search(r"""['"]""", value) else value

    from app.services.photo_fill import invalid_video_fragment
    conflicts = {int(n) for n, value in answers.items() if str(n).isdecimal()
                 and isinstance(value, str) and fill.get("language") == "c" and invalid_video_fragment(value)}
    indices = set()
    for n, original in (previous or {}).items():
        answer = answers.get(str(n))
        if isinstance(answer, str) and key(answer) != key(original):
            conflicts.add(n)
        elif (isinstance(answer, str) and original.rstrip().endswith(";") and not answer.rstrip().endswith(";")
              and not re.search(r"/\*\[" + str(n) + r"\]\*/\s*;", str(fill.get("template", "")))):
            conflicts.add(n)
    # Observations can quote the full marked statement instead of its RHS.
    # Accept only the exact statement reconstructed with the student's answer.
    lines = {}
    if fill.get("language") == "c" and isinstance(fill.get("template"), str):
        from app.services.photo_fill import source_tokens
        from app.services.fill_analysis import marker_matches
        for line in fill["template"].splitlines():
            slots = list(marker_matches(line, "c"))
            if len(slots) == 1:
                slot = slots[0]
                number = slot[1] or slot[2]
                value = answers.get(number)
                if isinstance(value, str) and value.strip():
                    lines[number] = source_tokens(line[:slot.start()] + value + line[slot.end():], "c")
    for obs in observations if isinstance(observations, list) else []:
        if not isinstance(obs, dict) or type(obs.get("frame_index")) is not int:
            continue
        for match in _OBSERVED_SLOT.finditer(str(obs.get("description", ""))):
            # "空1至空5：`first`、..." does not bind the first quoted statement to slot 5.
            if re.search(r"空(?:位|题)?\s*\[?\d+\]?\s*(?:至|到|[-~～])\s*$", match.string[:match.start()]):
                continue
            number = match[1]
            answer = answers.get(number)
            if int(number) in conflicts or (isinstance(answer, str) and (
                    (key(answer) != key(match[2] or match[3]) and
                     (number not in lines or source_tokens(match[2] or match[3], "c") != lines[number])) or
                    (obs.get("uncertain") and re.search(r"混淆|模糊|不清|存疑|看不准", obs["description"])))):
                conflicts.add(int(number))
                indices.add(obs["frame_index"])
    for number, original in (prior or {}).items():
        answer = answers.get(str(number))
        if isinstance(answer, str) and key(answer) != key(original):
            if str(number) in lines and source_tokens(original, "c") == lines[str(number)]:
                continue
            conflicts.add(number)
    if conflicts:
        fill = {**fill, "uncertain": [*fill.get("uncertain", []), *sorted(conflicts)]}
    return fill, indices


def _split_fill_observations(rows):
    """Keep the original frame and all text when a model groups several slots."""
    if not isinstance(rows, list):
        return rows
    result = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("keywords"), list):
            words = row["keywords"]
            if len(words) > 4 and all(isinstance(w, str) and 0 < len(w.strip()) <= 24 for w in words):
                row = {**row, "keywords": list(dict.fromkeys(words))[:4]}
        text = row.get("description") if isinstance(row, dict) else None
        if isinstance(text, str) and 120 < len(text) <= 1920:
            while len(text) > 120:
                cut = max(text.rfind(ch, 0, 120) for ch in "。；，\n") + 1
                cut = cut if cut >= 60 else 120
                result.append({**row, "description": text[:cut]})
                text = text[cut:]
            if text.strip():
                result.append({**row, "description": text})
        else:
            result.append(row)
    return result


def _marked_python_refs(source, code):
    """Recover only explicitly numbered statements on the same code skeleton."""
    from app.services.fill_analysis import TEMPLATE_TOKEN
    from app.services.photo_fill import _CIRCLED, _END_LABEL, _strip_python_comment_preserving_strings

    def layout(text):
        tags = {}
        for token in TEMPLATE_TOKEN["python"].finditer(text):
            if tag := _END_LABEL.fullmatch(token[0]):
                tags[text.count("\n", 0, token.start())] = tag[1].translate(_CIRCLED)
        rows, marked = [], {}
        for i, line in enumerate(text.splitlines()):
            body = _strip_python_comment_preserving_strings(line).rstrip()
            if i in tags:
                key = tags[i]
                if not body or key in marked:
                    return None, {}
                marked[key] = body
                rows.append(("slot", key))
            elif body:
                rows.append(("code", body))
        return rows, marked

    original, _ = layout(source)
    corrected, refs = layout(code)
    if original and original == corrected:
        return refs
    # The solution may omit all labels. Use positions only when every
    # unmarked statement is anchored at exactly the same position.
    if not original or not corrected or refs or len(original) != len(corrected):
        return {}
    anchors = [i for i, row in enumerate(original) if row[0] == "code"]
    if not anchors or any(original[i] != corrected[i] for i in anchors):
        return {}
    return {key: corrected[i][1] for i, (kind, key) in enumerate(original) if kind == "slot"}


def _video_transcript(fill, summary, observations, reply="", *, frame_paths=()):
    """Keep video slot identity independent of the corrected program."""
    from app.services.photo_fill import _CIRCLED, _END_LABEL
    from app.services.fill_analysis import TEMPLATE_TOKEN

    fill = dict(fill)
    for field in ("template", "raw_source"):
        value = fill.get(field)
        if isinstance(value, list) and all(isinstance(s, str) for s in value):
            fill[field] = "\n".join(value)
    language = fill.get("language")
    source = fill.get("raw_source") or fill.get("template")
    if language not in ("c", "python") or not isinstance(source, str):
        return fill
    answers, refs = fill.get("answers", {}), fill.get("references", {})
    if not isinstance(answers, dict) or not isinstance(refs, dict) or not isinstance(fill.get("uncertain", []), list):
        return fill
    doubts = set(map(str, fill.get("uncertain", [])))
    labels = {}
    for token in TEMPLATE_TOKEN[language].finditer(source):
        if tag := _END_LABEL.fullmatch(token[0]):
            labels[source.count("\n", 0, token.start())] = tag[1].translate(_CIRCLED)
    evidence = [str(summary), *(str(o.get("description", "")) for o in (observations if isinstance(observations, list) else [])
                                if isinstance(o, dict))]
    counts = {int(n) for text in evidence for n in re.findall(r"(\d{1,3})\s*(?:个|处|道)\s*(?:填空|空位|空格)", text)}
    ids = set(labels.values()) | set(map(str, answers)) | set(map(str, refs))
    visible = fill.get("visible_ids")
    if isinstance(visible, list):
        ids.update(str(n).translate(_CIRCLED) for n in visible)
    ids.update(m[1] for text in evidence for m in _OBSERVED_SLOT.finditer(text))
    # A compressed numbering cannot be mapped back by position. Request a reread.
    supplied = set(labels.values()) if fill.get("raw_source") else answers.keys() | refs.keys()
    if any(total > len(supplied) for total in counts) or (supplied and not ids <= supplied):
        doubts.update(answers or labels.values())

    if language == "c" and not fill.get("raw_source"):
        lines = source.splitlines()
        slot_re = re.compile(r"/\*\[(\d+)\]\*/|___(\d+)___")
        # 1. 若 C 模板不含任何占位符，但完整保留了所有 // 填空题① 等行尾标号，转交 raw_source 走既有 _raw_c_slots 切分。
        has_any_slot = bool(slot_re.search(source))
        if not has_any_slot and labels and len(labels) >= len(ids) and not doubts:
            fill = {**fill, "raw_source": source}
            fill.pop("template", None)
            fill["uncertain"] = [int(n) if n.isdecimal() else n for n in sorted(doubts)]
            return fill
        # 2. 行尾标号与同行占位符编号冲突校验（如 // 填空题② 行中写了 /*[3]*/ 或单行单标号塞入多个占位符）
        for index, line in enumerate(lines):
            tag = labels.get(index)
            if not tag:
                continue
            code_part = line[:line.rfind("//")]
            slots = list(slot_re.finditer(code_part))
            slot_nums = [m[1] or m[2] for m in slots]
            if len(slot_nums) > 1:
                doubts.update(slot_nums)
                doubts.add(tag)
            elif len(slot_nums) == 1 and slot_nums[0] != tag:
                doubts.add(slot_nums[0])
                doubts.add(tag)
        # 3. 碎片化空位导致空外残留错值检查：answers[k] == references[k]，但模板该行代入后在修正版源码中缺失
        if reply and not doubts:
            from app.services.photo_fill import source_tokens
            try:
                _, delivered_c = parse_generated_code_or_infer(reply)
            except ValueError:
                delivered_c = ""
            if delivered_c:
                delivered_lines = {tuple(source_tokens(ln.split("//", 1)[0], "c")) for ln in delivered_c.splitlines()}
                for index, line in enumerate(lines):
                    code_part = line.split("//", 1)[0]
                    slots = list(slot_re.finditer(code_part))
                    if len(slots) != 1:
                        continue
                    slot = slots[0]
                    key = slot[1] or slot[2]
                    ans, ref = answers.get(key), refs.get(key)
                    if not isinstance(ans, str) or not isinstance(ref, str):
                        continue
                    if source_tokens(ans, "c") == source_tokens(ref, "c"):
                        rebuilt = code_part[:slot.start()] + ref + code_part[slot.end():]
                        toks = tuple(source_tokens(rebuilt, "c"))
                        if toks and toks not in delivered_lines:
                            head_toks = toks[:min(4, len(toks))]
                            if len(head_toks) >= 3 and any(d[:len(head_toks)] == head_toks and d != toks for d in delivered_lines):
                                doubts.add(key)

    if language == "python":
        lines = source.splitlines()
        answers, refs = answers.copy(), refs.copy()
        if fill.get("raw_source") and reply:
            if frame_paths:
                from app.services.video_indent import aligned_blocks
                for i in aligned_blocks(lines, labels, frame_paths):
                    prefix = lines[i-1][:len(lines[i-1]) - len(lines[i-1].lstrip())]
                    lines[i] = prefix + lines[i].lstrip()
                source = fill["raw_source"] = "\n".join(lines)
            # A model may indent every reference relative to a fictitious
            # wrapper. Only align references with a unique corrected line.
            from app.services.photo_fill import _strip_python_comment_preserving_strings
            try:
                _, code = parse_generated_code_or_infer(reply)
            except ValueError:
                code = ""
            if code and not doubts and len(labels) == len(ids):
                recovered = _marked_python_refs(source, code)
                # A reference copied from an adjacent fixed line would
                # duplicate that line instead of preserving the matching slot.
                for i, key in labels.items():
                    if (isinstance(refs.get(key), str) and key in recovered
                            and recovered[key] == _strip_python_comment_preserving_strings(lines[i]).rstrip()
                            and any(j not in labels and 0 <= j < len(lines)
                                    and refs[key].strip() == _strip_python_comment_preserving_strings(lines[j]).strip()
                                    for j in (i - 1, i + 1))):
                        refs[key] = recovered[key]
                if all(k in recovered and isinstance(v, str) and v.strip() == recovered[k].strip()
                       for k, v in refs.items()):
                    refs = {**recovered, **refs}
            by_body = {}
            for corrected in code.splitlines():
                stmt = _strip_python_comment_preserving_strings(corrected).rstrip()
                if stmt:
                    by_body.setdefault(stmt.lstrip(), set()).add(stmt)
            for n, ref in refs.items():
                matches = by_body.get(_strip_python_comment_preserving_strings(ref).strip()) if isinstance(ref, str) else None
                if matches and len(matches) == 1:
                    refs[n] = next(iter(matches))
            fill["references"] = refs
            # Generated commentary on an identical, correctly indented line
            # is not independent evidence of an indentation error.
            if isinstance(fill.get("contexts"), dict):
                contexts = fill["contexts"].copy()
                for index, n in labels.items():
                    original = _strip_python_comment_preserving_strings(lines[index])
                    if original and original == refs.get(n) and original in by_body.get(original.strip(), ()):
                        contexts.pop(n, None)
                fill["contexts"] = contexts
        for index, line in enumerate(lines):
            tag = labels.get(index)
            body = line[:line.rfind("#")].rstrip() if tag else line
            if fill.get("raw_source"):
                if tag and re.match(r"^\s*(?:[+\-*/%]|//)=", body):
                    doubts.add(tag)
                continue
            slots = list(re.finditer(r"___(\d+)___|/\*\[(\d+)\]\*/", body))
            if len(slots) != 1:
                continue
            slot = slots[0]
            n = slot[1] or slot[2]
            if tag and n != tag:
                doubts.add(n)
                continue
            before, after = body[:slot.start()], body[slot.end():]
            answer, ref = answers.get(n), refs.get(n)
            if not isinstance(answer, str) or not isinstance(ref, str):
                continue
            if not before.strip() and re.match(r"^\s*(?:[+\-*/%]|//)=", answer):
                doubts.add(n)
                continue
            if not tag or not before.strip():
                continue
            # Expand a labelled fragment once, including f-string expressions.
            # Keep student and reference substitutions completely separate.
            def expand(value):
                if after.strip() == ":" and value.rstrip().endswith(":"):
                    value = value.rstrip()[:-1]
                return before + value + after
            answers[n], refs[n] = expand(answer), expand(ref)
            lines[index] = f"___{n}___"
        if not fill.get("raw_source"):
            fill.update(template="\n".join(lines), answers=answers, references=refs)
    fill["uncertain"] = [int(n) if n.isdecimal() else n for n in sorted(doubts)]
    return fill


def _bind_scrolling_c_slots(fill, observations, reply=""):
    """Keep statement boundaries from numbered C lines and independent frame readings."""
    from app.services.fill_analysis import TEMPLATE_TOKEN, marker_matches
    from app.services.photo_fill import _CIRCLED, _END_LABEL, source_tokens

    template = fill.get("template")
    if (fill.get("language") != "c" or not isinstance(template, str)
            or not isinstance(fill.get("answers"), dict) or not isinstance(fill.get("uncertain", []), list)):
        return fill
    answers = fill["answers"].copy()
    doubts = set(map(str, fill.get("uncertain", [])))
    observed, tentative = {}, {}
    for obs in observations if isinstance(observations, list) else []:
        if not isinstance(obs, dict):
            continue
        readings = tentative if obs.get("uncertain") else observed
        for hit in _OBSERVED_SLOT.finditer(str(obs.get("description", ""))):
            readings.setdefault(hit[1], set()).add(hit[2] or hit[3])

    # A visible labelled statement can survive even if its answers entry was omitted.
    # Do not take text from the proposed solution or from a C string literal.
    markers = list(marker_matches(template, "c"))
    marked = {m[1] or m[2] for m in markers}
    # A quoted full line can prove that the assignment prefix belongs
    # inside the slot. Keep the answer intact and expand its reference.
    refs = fill.get("references")
    if isinstance(refs, dict):
        for marker in reversed(markers):
            key = marker[1] or marker[2]
            answer, ref = answers.get(key), refs.get(key)
            if (not isinstance(answer, str) or not isinstance(ref, str) or key in doubts
                    or observed.get(key) != {answer} or ";" in answer):
                continue
            start = template.rfind("\n", 0, marker.start()) + 1
            prefix = template[start:marker.start()]
            lhs = re.search(r"(?:^|;)\s*([A-Za-z_]\w*)\s*=\s*$", prefix)
            if not lhs or not re.match(re.escape(lhs[1]) + r"\s*=(?!=)", answer.strip()):
                continue
            if not template[marker.end():].lstrip().startswith(";") or re.search(r"[;=]", ref):
                continue
            line = source_tokens(prefix[:lhs.start(1)] + answer + ";", "c")
            if not any(source_tokens(quote, "c") == line for obs in observations or []
                       if isinstance(obs, dict) and not obs.get("uncertain")
                       if any(m[1] == key for m in _OBSERVED_SLOT.finditer(str(obs.get("description", ""))))
                       for quote in str(obs.get("description", "")).split(chr(96))[1::2]):
                continue
            template = template[:start + lhs.start(1)] + template[marker.start():]
            refs = {**refs, key: lhs[1] + " = " + ref}
            fill = {**fill, "template": template, "references": refs}
        markers = list(marker_matches(template, "c"))
    labelled = {}
    for token in TEMPLATE_TOKEN["c"].finditer(template):
        if token[0].startswith("//") and (label := _END_LABEL.fullmatch(token[0])):
            key = label[1].translate(_CIRCLED)
            line = template[template.rfind("\n", 0, token.start())+1:token.start()].strip()
            labelled.setdefault(key, []).append(line)
    for key, lines in labelled.items():
        if key in marked or key in doubts or len(lines) != 1 or str(answers.get(key, "")).strip():
            continue
        line = lines[0]
        if (re.fullmatch(r"(?:int|long|double|float|char)\s+\w+\s*=\s*[^;{}]+;", line)
                and not list(marker_matches(line, "c"))):
            answers[key] = line

    # When a whole-line marker contains only a predicate, retain the observed
    # control keyword outside the slot. Never infer it from the corrected code.
    edits, pending = [], set()
    uncertain = list(fill.get("uncertain", []))
    for m in markers:
        key = m[1] or m[2]
        answer = answers.get(key)
        if not isinstance(answer, str) or not answer.strip() or key in doubts:
            continue
        left = template[template.rfind("\n", 0, m.start())+1:m.start()]
        right = template[m.end():].partition("\n")[0].split("//", 1)[0].strip()
        if left.strip() or right not in ("", "{"):
            continue
        tokens = source_tokens(answer, "c")
        if not tokens or tokens[0] in ("if", "while") or ";" in tokens:
            continue
        readings = observed.get(key) or tentative.get(key, ())
        wrappers = {match[1] for value in readings
                    if (match := re.fullmatch(r"\s*(if|while)\s*\((.+)\)\s*\{?\s*", value))
                    and source_tokens(match[2], "c") == tokens}
        if len(wrappers) == 1:
            edits.append((m.start(), m.end(), f"{wrappers.pop()} ({m[0]})", int(key)))
            if key not in observed:
                pending.add(int(key))
        elif any(t in tokens for t in ("==", "!=", "<", ">", "<=", ">=")):
            uncertain.append(int(key))
    def render(exclude=()):
        text = fill["template"]
        for start, end, replacement, number in reversed(edits):
            if number not in exclude:
                text = text[:start] + replacement + text[end:]
        return text

    template = render()
    if pending:
        # Frame uncertainty alone cannot establish a wrapper. Require an exact
        # whole-program cross-check, keeping the student's own condition unchanged.
        from app.services.photo_fill import _same_solution
        from app.services.fill_analysis import filled_source, template_blanks
        refs = fill.get("references")
        try:
            _, delivered = parse_generated_code_or_infer(reply)
            blanks = template_blanks(template, "c")
            if not isinstance(refs, dict) or not all(isinstance(refs.get(str(b.id)), str) for b in blanks):
                raise ValueError("missing reference")
            reference, _ = filled_source(template, blanks, {b.id: refs[str(b.id)] for b in blanks})
            verified = _same_solution(reference, delivered, "c")
        except ValueError:
            verified = False
        if not verified:
            template = render(pending)
            uncertain.extend(sorted(pending))
    return {**fill, "template": template, "answers": answers, "uncertain": uncertain}


def _preserve_video_semicolons(fill, witnessed):
    """Remember explicit C delimiters within one video request, never from solution code."""
    from app.services.fill_analysis import marker_matches
    from app.services.photo_fill import _CIRCLED, _END_LABEL, source_tokens

    template, answers = fill.get("template"), fill.get("answers")
    if (fill.get("language") != "c" or not isinstance(template, str)
            or not isinstance(answers, dict) or not isinstance(fill.get("uncertain", []), list)):
        return fill
    doubtful = set(map(str, fill.get("uncertain", [])))
    lines = template.split("\n")
    seen = set()
    for i, line in enumerate(lines):
        code, sep, comment = line.partition("//")
        tag = _END_LABEL.fullmatch(sep + comment) if sep else None
        label = tag[1].translate(_CIRCLED) if tag else None
        slots = list(marker_matches(code, "c"))
        if len(slots) > 1:
            continue
        slot = slots[0] if slots else None
        key = (slot[1] or slot[2]) if slot else label
        if not key or key in doubtful or (label and key != label):
            continue
        answer = answers.get(key)
        if not isinstance(answer, str):
            continue
        tokens = tuple(source_tokens(answer, "c"))
        if not tokens or any(t in tokens for t in (";", "{", "}")):
            continue
        identity = (key, tokens)
        if slot:
            if code[:slot.start()].strip():
                continue
            tail = code[slot.end():].strip()
            refs = fill.get("references")
            ref = refs.get(key) if isinstance(refs, dict) else None
            # A reference that explicitly adds a semicolon may be correcting the student.
            if (not tail and identity in witnessed and isinstance(ref, str)
                    and ref.strip() and ";" not in source_tokens(ref, "c")):
                lines[i] = line[:slot.end()] + ";" + line[slot.end():]
            elif tail == ";":
                seen.add(identity)
        elif tuple(source_tokens(code, "c")) == tokens + (";",):
            seen.add(identity)
    witnessed.update(seen)
    return {**fill, "template": "\n".join(lines)}


def _video_slot_boundaries(fill):
    from app.services.photo_fill import _CIRCLED, source_tokens
    from app.services.fill_analysis import marker_matches
    fill = dict(fill)
    for field in ("answers", "references", "contexts"):
        values = fill.get(field)
        if isinstance(values, dict):
            normalized = {str(k).translate(_CIRCLED): v for k, v in values.items()}
            if len(normalized) == len(values):
                fill[field] = normalized
    if isinstance(fill.get("uncertain"), list):
        fill["uncertain"] = [str(n).translate(_CIRCLED) for n in fill["uncertain"]]
    template = fill.get("template")
    if (fill.get("language") != "c" or not isinstance(template, str)
            or not isinstance(fill.get("answers"), dict) or not isinstance(fill.get("references"), dict)
            or not isinstance(fill.get("uncertain", []), list)):
        return fill
    answers, refs = fill["answers"].copy(), fill["references"].copy()
    for parts in (answers, refs):
        for key, value in parts.items():
            if isinstance(value, str) and re.fullmatch(r"\x60[^\x60\n]+\x60", value):
                parts[key] = value[1:-1]
    doubts = list(fill.get("uncertain", []))
    lines = template.split("\n")
    for i, line in enumerate(lines):
        code, sep, comment = line.partition("//")
        trailing = re.fullmatch(r"(\s*填空题\s*([①-⑳0-9]+)\s*)/\*\[(\d+)\]\*/\s*", comment)
        if not trailing:
            label = re.fullmatch(r"\s*填空题?\s*([①-⑳0-9]+)\s*", comment)
            if label:
                k = label[1].translate(_CIRCLED)
                loop = re.fullmatch(r"(\s*for\s*\([^;]*;\s*)([^;]+?)(\s*;[^;]*\)\s*\{?\s*)", code)
                if (loop and isinstance(answers.get(k), str) and isinstance(refs.get(k), str)
                        and not list(marker_matches(code, "c")) and ";" not in refs[k]
                        and source_tokens(loop[2], "c") in (source_tokens(answers[k], "c"), source_tokens(refs[k], "c"))
                        and re.fullmatch(r"[^;{}]+", answers[k])):
                    lines[i] = loop[1] + f"/*[{k}]*/" + loop[3] + "//" + comment
                    continue
            if label and code.strip().endswith(";"):
                k = label[1].translate(_CIRCLED)
                if (isinstance(answers.get(k), str) and isinstance(refs.get(k), str)
                        and refs[k].strip().endswith(";") and not list(marker_matches(code, "c"))
                        and source_tokens(code, "c") == source_tokens(answers[k], "c")):
                    lines[i] = code[:len(code)-len(code.lstrip())] + f"/*[{k}]*/ //" + comment
                    continue
        if trailing and trailing[2].translate(_CIRCLED) == trailing[3]:
            k = trailing[3]
            answer = answers.get(k)
            if (isinstance(answer, str) and answer.strip() and
                    source_tokens(code, "c") == source_tokens(answer, "c")):
                lines[i] = code[:len(code)-len(code.lstrip())] + f"/*[{k}]*/ //{trailing[1]}"
                if not refs.get(k):
                    refs.pop(k, None)
            continue
        matches = list(marker_matches(code, "c"))
        # One numbered line may initialize two variables under a single label.
        if not trailing and len(matches) == 2 and matches[0][0] == matches[1][0] and label:
            key = label[1].translate(_CIRCLED)
            pair = re.fullmatch(r"\s*(\w+)\s*=\s*(/\*\[\d+\]\*/);\s*(\w+)\s*=\s*\2;\s*", code)
            if pair and pair[2] == f"/*[{key}]*/" and all(
                isinstance(value, str) and re.fullmatch(
                    rf"\s*{pair[1]}\s*=\s*[^;{{}}]+;\s*{pair[3]}\s*=\s*[^;{{}}]+;\s*", value)
                for value in (answers.get(key), refs.get(key))
            ):
                lines[i] = code[:len(code)-len(code.lstrip())] + pair[2] + " //" + comment
                continue
        if len(matches) != 1:
            continue
        m = matches[0]
        k = m[1] or m[2]
        ans, ref = answers.get(k), refs.get(k)
        if not isinstance(ans, str):
            continue
        before, after = code[:m.start()], code[m.end():]
        # The reference predicate may already be printed before a whole-line slot.
        head = re.fullmatch(r"(\s*)(if|while)\s*\((.+)\)\s*\{\s*", before)
        if head and not after.strip() and isinstance(ref, str):
            whole = re.fullmatch(head[2] + r"\s*\((.+)\)\s*\{", ans.strip())
            if whole and source_tokens(head[3], "c") == source_tokens(ref, "c"):
                lines[i] = head[1] + line[m.start():]
                refs[k] = before.strip()
                continue
        # A comparison slot may contain the whole predicate, or just its operator.
        op = r"(?:==|!=|>=|<=|<|>)"
        loop = re.fullmatch(r"(\s*for\s*\([^;]*;\s*)(\w+)\s*(" + op + r")\s*", before)
        if loop and after.lstrip().startswith(";") and isinstance(ref, str):
            predicate = re.compile(re.escape(loop[2]) + r"\s*" + op + r"\s*[^;<>!=&|]+")
            if all(predicate.fullmatch(value.strip()) for value in (ans, ref)):
                lines[i] = loop[1] + line[m.start():]
                continue
        condition = re.fullmatch(r"(.*?\bif\s*\(\s*)(.+?)\s*", before)
        end = re.fullmatch(r"\s*(.+?)(\)\s*\{?\s*)", after)
        if condition and end and isinstance(ref, str):
            left, right = condition[2], end[1]
            def operator(value):
                if re.fullmatch(op, value.strip()):
                    return value.strip()
                pair = re.fullmatch(r"([^<>=!&|]+?)\s*(" + op + r")\s*([^<>=!&|]+)", value.strip())
                if (pair and source_tokens(pair[1], "c") == source_tokens(left, "c")
                        and source_tokens(pair[3], "c") == source_tokens(right, "c")):
                    return pair[2]
            original, fixed = operator(ans), operator(ref)
            if original and fixed:
                answers[k], refs[k] = original, fixed
                continue
        lhs = re.fullmatch(r"(\s*)(\w+)\s*([+*/%&|^-]=|=)\s*", before)
        if lhs and re.match(re.escape(lhs[2])+r"\s*"+re.escape(lhs[3])+r"(?!=)", ans.strip()):
            if not isinstance(ref, str) or not ref.strip() or after.strip() != ";" or ";" in ans.rstrip(";"):
                doubts.append(k)
                continue
            if not re.match(re.escape(lhs[2])+r"\s*[+*/%&|^-]?=(?!=)", ref.strip()):
                refs[k] = f"{lhs[2]} {lhs[3]} {ref}"
            lines[i] = lhs[1]+line[m.start():]
        elif (re.fullmatch(r"\s*\w+\s*", before) and after.strip() == ";"
              and isinstance(ref, str) and all(re.fullmatch(re.escape(before.strip()) + r"\s*(?:\+\+|--)", item.strip())
                                                for item in (ans, ref))):
            answers[k], refs[k] = ans.strip()[-2:], ref.strip()[-2:]
        elif (re.fullmatch(r"\s*\w+\s*", before) and after.strip() == ";"
              and re.fullmatch(r"[+-]\s*\d+", ans.strip()) and re.match(r"[+-]=", str(ref).strip())):
            doubts.append(k)
    # Some replies duplicate the corrected program as raw_source. Never treat
    # it as student code when the complete template independently proves this.
    raw = fill.get("raw_source")
    if isinstance(raw, list) and all(isinstance(line, str) for line in raw):
        raw = "\n".join(raw)
    if isinstance(raw, str) and raw and answers and refs:
        reconstructed = "\n".join(lines)
        slots = list(marker_matches(reconstructed, "c"))
        ids = [m[1] or m[2] for m in slots]
        if (len(set(ids)) == len(ids) and set(ids) == set(answers) == set(refs)
                and all(isinstance(refs[k], str) and isinstance(answers[k], str) for k in ids)):
            for slot, k in reversed(list(zip(slots, ids))):
                reconstructed = reconstructed[:slot.start()] + refs[k] + reconstructed[slot.end():]
            if source_tokens(reconstructed, "c") == source_tokens(raw, "c"):
                fill.pop("raw_source", None)
                for k in ids:
                    array = re.fullmatch(r"\w+\s*\[(.+)\]", refs[k])
                    if array and source_tokens(array[1], "c") == source_tokens(answers[k], "c"):
                        doubts.append(k)
    return {**fill, "template":"\n".join(lines), "answers":answers, "references":refs, "uncertain":doubts}


def _expand_video_updates(fill, reply):
    """Keep observations bound to the original fragment before expanding its scope."""
    from app.services.fill_analysis import template_blanks
    t_cur = fill.get("template")
    if (fill.get("language") != "c" or not isinstance(t_cur, str)
            or not isinstance(fill.get("answers"), dict) or not isinstance(fill.get("references"), dict)):
        return fill
    try:
        _, delivered_c = parse_generated_code_or_infer(reply)
        blanks = template_blanks(t_cur, "c")
    except ValueError:
        return fill
    ans_cur, ref_cur = fill["answers"].copy(), fill["references"].copy()
    for blank in reversed(blanks):
        key = str(blank.id)
        # Expand a numeric slot only if a unique delivered update differs in sign.
        line_start = t_cur.rfind("\n", 0, blank.start) + 1
        update = re.fullmatch(r"(\s*)([a-zA-Z_]\w*)\s*([+-]=)\s*", t_cur[line_start:blank.start])
        if (update and ans_cur.get(key) == ref_cur.get(key) == "1"
                and re.fullmatch(r"\s*;\s*(?://.*)?", t_cur[blank.end:].split("\n")[0])):
            name, old = update[2], update[3]
            candidates = re.findall(r"(?m)^[ \t]*" + name + r"\s*([+-]=\s*1|\+\+|--)\s*;", delivered_c)
            if len(candidates) == 1 and candidates[0][0] != old[0]:
                ans_cur[key], ref_cur[key] = name + " " + old + " 1", name + " " + candidates[0]
                t_cur = t_cur[:line_start] + update[1] + t_cur[blank.start:]
    return {**fill, "template": t_cur, "answers": ans_cur, "references": ref_cur}


def _align_video_conditions(fill, reply=""):
    """Align a whole condition with a condition-only slot, without guessing missing text."""
    from app.services.fill_analysis import template_blanks

    template = fill.get("template")
    if fill.get("language") != "c" or not isinstance(template, str) or not isinstance(fill.get("answers"), dict):
        return fill
    try:
        blanks = template_blanks(template, "c")
    except ValueError:
        return fill
    # A trailing marker sometimes labels the preceding expression instead of
    # replacing it. Relocate only an exact, complete predicate or assignment RHS.
    from app.services.photo_fill import source_tokens
    edits = []
    for blank in blanks:
        answer = fill["answers"].get(str(blank.id))
        if not isinstance(answer, str) or not answer.strip():
            continue
        start = template.rfind("\n", 0, blank.start) + 1
        prefix = template[start:blank.start]
        suffix = template[blank.end:].partition("\n")[0].strip()
        if suffix and not suffix.startswith("//"):
            continue
        match = (re.fullmatch(r"\s*(?:while|if)\s*\(([^;{}]+)\)\s*\{\s*", prefix)
                 or re.fullmatch(r"\s*[A-Za-z_]\w*\s*=\s*([^;{}]+);\s*", prefix))
        if match and source_tokens(match[1], "c") == source_tokens(answer, "c"):
            edits.append((start + match.start(1), blank.end,
                          template[blank.start:blank.end] + prefix[match.end(1):].rstrip()))
    for start, end, text in reversed(edits):
        template = template[:start] + text + template[end:]
    if edits:
        blanks = template_blanks(template, "c")
    aligned = dict(fill, template=template)
    for field in ("answers", "references"):
        if not isinstance(fill.get(field), dict):
            continue
        parts = aligned[field] = dict(fill[field])
        for blank in blanks:
            key = str(blank.id)
            if not isinstance(parts.get(key), str):
                continue
            head = re.search(r"\b(if|while)\s*\(\s*$", template[:blank.start])
            if head and template[blank.end:].lstrip().startswith(")"):
                match = re.fullmatch(head[1] + r"\s*\((.+)\)", parts[key].strip())
                if match:
                    parts[key] = match[1].strip()
    # 通用 C 模板占位符边界对齐（长短片通用）：
    # 1) for(init; /*[k]*/) 缺第3段步进，且 answers[k] 无分号而 references[k] 为 "<cond>; <step>"；
    # 2) if/while(/*[k]*/ <tail>) 占位符右侧重复残留比较尾部（如 == 1）；
    # 3) lhs = <head> /*[k]*/; 占位符左侧重复残留表达式前缀（如 p = a /*[1]*/;）。
    if isinstance(aligned.get("answers"), dict) and isinstance(aligned.get("references"), dict):
        delivered_c = ""
        if reply:
            try:
                _, delivered_c = parse_generated_code_or_infer(reply)
            except ValueError:
                delivered_c = ""
        delivered_lines = ({tuple(source_tokens(ln.split("//", 1)[0], "c")) for ln in delivered_c.splitlines()}
                           if delivered_c else set())
        t_cur = aligned["template"]
        ans_cur = dict(aligned["answers"])
        ref_cur = dict(aligned["references"])
        changed = False
        for blank in reversed(template_blanks(t_cur, "c")):
            key = str(blank.id)
            ans, ref = ans_cur.get(key), ref_cur.get(key)
            if not isinstance(ans, str) or not isinstance(ref, str) or not ans.strip() or not ref.strip():
                continue
            line_start = t_cur.rfind("\n", 0, blank.start) + 1
            line_end = t_cur.find("\n", blank.end)
            if line_end == -1:
                line_end = len(t_cur)
            before = t_cur[line_start:blank.start]
            after = t_cur[blank.end:line_end]
            after_code = after.split("//", 1)[0]

            # 1a) for(/*[k]*/) -> for(init; /*[k]*/; step) 当 ref 含三段而 ans 仅为中间条件
            if (re.search(r"\bfor\s*\(\s*$", before)
                    and re.match(r"\s*\)", after_code)
                    and ";" not in ans
                    and ref.count(";") == 2):
                ref_init, ref_cond, ref_step = (part.strip() for part in ref.split(";", 2))
                if ref_init and ref_cond and ref_step and source_tokens(ref_cond, "c") == source_tokens(ans, "c"):
                    t_cur = t_cur[:blank.start] + f"{ref_init}; " + t_cur[blank.start:blank.end] + f"; {ref_step}" + t_cur[blank.end:]
                    ref_cur[key] = ref_cond
                    changed = True
                    continue

            # 1b) for(init; /*[k]*/) -> for(init; /*[k]*/; step)
            if (re.search(r"\bfor\s*\([^;()]+;\s*$", before)
                    and re.match(r"\s*\)", after_code)
                    and ";" not in ans
                    and ref.count(";") == 1):
                ref_cond, ref_step = (part.strip() for part in ref.split(";", 1))
                if ref_cond and ref_step and source_tokens(ref_cond, "c") == source_tokens(ans, "c"):
                    t_cur = t_cur[:blank.end] + f"; {ref_step}" + t_cur[blank.end:]
                    ref_cur[key] = ref_cond
                    changed = True
                    continue

            # 2) if/while(/*[k]*/ == 1) -> if/while(/*[k]*/) 当 ans/ref 已含完整比较表达式
            tail_m = re.match(r"(\s*(?:==|!=|<=|>=|<|>)\s*[^;()]+?)(\s*\))", after_code)
            if re.search(r"\b(?:if|while)\s*\(\s*$", before) and tail_m:
                tail_toks = source_tokens(tail_m[1], "c")
                ans_toks = source_tokens(ans, "c")
                ref_toks = source_tokens(ref, "c")
                if (tail_toks and len(ans_toks) > len(tail_toks) and ans_toks[-len(tail_toks):] == tail_toks
                        and any(op in ref_toks for op in ("==", "!=", "<=", ">=", "<", ">"))):
                    rebuilt = before + ref + after_code[tail_m.start(2):]
                    if not delivered_lines or tuple(source_tokens(rebuilt, "c")) in delivered_lines:
                        t_cur = t_cur[:blank.end] + t_cur[blank.end + tail_m.start(2):]
                        changed = True
                        continue

            # 3) lhs = <head> /*[k]*/; -> lhs = /*[k]*/; 当 ans 以运算符开头且 ref 重复了 <head>
            pref_m = re.search(r"([A-Za-z_]\w*\s*=\s*)([A-Za-z_]\w*)\s+$", before)
            if (pref_m and after_code.lstrip().startswith(";")
                    and re.match(r"^[+\-*/%]\s*", ans.strip())):
                head_id = pref_m[2]
                ref_toks = source_tokens(ref, "c")
                if ref_toks and ref_toks[0] == head_id:
                    rebuilt = before[:pref_m.start(2)] + ref + after_code
                    if not delivered_lines or tuple(source_tokens(rebuilt, "c")) in delivered_lines:
                        t_cur = t_cur[:line_start + pref_m.start(2)] + t_cur[blank.start:]
                        ans_cur[key] = f"{head_id} {ans.strip()}"
                        changed = True
                        continue
        if changed:
            aligned = {**aligned, "template": t_cur, "answers": ans_cur, "references": ref_cur}
    return aligned


def _suspect_video_slots(draft):
    """Check ambiguous operators and output arguments against the actual pixels."""
    from app.services.fill_analysis import template_blanks
    if draft.language != "c":
        return set()
    from app.services.photo_fill import unmapped_video_labels
    suspects = {n for n, value in draft.answers.items()
                if (re.search(r"(?<![=!<>+*/%&|^-])=(?!=)", value) and "==" in draft.references.get(n, ""))
                or re.search(r"(?:^|[{;])\s*1\s*=(?!=)", value)}
    for blank in template_blanks(draft.template, "c"):
        value = draft.answers.get(blank.id, "").strip().rstrip(";")
        if re.fullmatch(r"\w+\s*(?:\+\+|--)", value):
            above = draft.template[:blank.start].splitlines()
            if above and not above[-1].strip():
                above.pop()
            if above and re.sub(r"\s+", "", above[-1].split("//")[0]).rstrip(";") == re.sub(r"\s+", "", value):
                suspects.add(blank.id)
        if (re.fullmatch(r"/\*\[\d+\]\*/", blank.context)
                and re.fullmatch(r"\w+\s*(?:\+\+|--)", draft.answers.get(blank.id, ""))
                and not draft.references.get(blank.id, "").endswith(";")):
            suspects.add(blank.id)
    return suspects | unmapped_video_labels(draft) | {blank.id for blank in template_blanks(draft.template, "c")
            if draft.answers.get(blank.id, "").strip().isdecimal()
            and draft.references.get(blank.id, "").strip().isidentifier()
            and re.search(r"\bprintf\s*\([^;\n]*,\s*$", draft.template[:blank.start])}


def _explain_delivery_profile(reply_text: str, question: str, *, allow_followup: bool, check_samples: bool) -> dict:
    """客观评估单轮视频讲解交付的真实有效性，绝不跨骨架拼装。"""
    from app.services.local_ide import explanation_reply_only
    from app.services.photo_fill import extract_photo_fill
    strict_problem = explanation_delivery_problem(
        reply_text, question, allow_followup=allow_followup, check_samples=check_samples,
    )
    hard_problem = explanation_delivery_problem(
        reply_text, question, allow_followup=allow_followup, check_samples=check_samples,
        allow_missing_comment=True,
    )
    reply_only = explanation_reply_only(reply_text, allow_followup=allow_followup)
    _, draft, detected = extract_photo_fill(reply_text, video=True)
    fill_usable = bool(draft is not None and not draft.blocked)
    fill_clean = bool(fill_usable and not draft.problem and not draft.uncertain)
    confirmed_slots = (
        len([k for k in draft.answers if k not in draft.uncertain])
        if fill_usable and draft.answers else 0
    )
    return {
        "reply_only": reply_only,
        "strict_problem": strict_problem,
        "hard_problem": hard_problem,
        "usable_delivery": (not reply_only) and (hard_problem is None),
        "fill_detected": detected,
        "fill_usable": fill_usable,
        "fill_clean": fill_clean,
        "confirmed_slots": confirmed_slots,
    }


def _unverified_video_reply(reply, confirmed=None, reviewed=""):
    """Keep the solution without grading a transcription awaiting review."""
    from app.services.photo_fill import extract_photo_fill
    cleaned, draft, detected = extract_photo_fill(reply, video=True)
    if detected and draft and not draft.problem and confirmed:
        _, newer, _ = extract_photo_fill(reviewed, video=True)
        safe = {n for n, value in confirmed.items() if draft.answers.get(n) == value and n not in draft.uncertain}
        if reviewed:
            safe = {n for n in safe if newer and not newer.problem and newer.language == draft.language
                    and n not in newer.uncertain and (newer.answers.get(n) == confirmed[n]
                    or (n not in newer.answers and newer.template == draft.template and n in draft.references))}
        if safe and draft.numbers - safe <= draft.references.keys():
            data = dict(language=draft.language, template=draft.template,
                        answers={str(n): draft.answers[n] for n in safe},
                        references={str(n): v for n, v in draft.references.items()},
                        uncertain=sorted(draft.numbers-safe))
            return "[图片填空]" + json.dumps(data, ensure_ascii=False) + "\n" + cleaned
    return "视频高清复核未确认原答，原答未验证。\n" + cleaned if detected else reply


def _should_keep_prior_delivery(prior: dict, retry: dict, *, is_reread: bool = False) -> bool:
    """重试/复核质量下降时保留前一轮整份可用交付；若新高清复核产出可用交付则不掩盖新视觉证据。"""
    if not prior["usable_delivery"]:
        return False
    # 1. 重试/复核退化为无源码追问或丢失硬性交付要素（完整源码/合法清单/讲解/自测样例）
    if not retry["usable_delivery"]:
        return True
    # 2. 同组画面的交付重试（无新高清视觉证据）：严禁破坏原本干净完整的填空骨架
    if not is_reread:
        if prior["fill_clean"] and not retry["fill_clean"]:
            return True
        if prior["fill_usable"] and not retry["fill_usable"]:
            return True
        if prior["fill_clean"] and retry["confirmed_slots"] < prior["confirmed_slots"]:
            return True
    return False


def _video_fill_record(fill, reply):
    """Trim trailing prose only when the entire replacement condition exists in delivered C."""
    answers, refs = fill.get("answers"), fill.get("references")
    if fill.get("language") != "c" or not isinstance(answers, dict) or not isinstance(refs, dict):
        return fill
    try:
        _, code = parse_generated_code_or_infer(reply)
    except ValueError:
        return fill
    conditions = {re.sub(r"\s+", "", s) for s in re.findall(r"\bif\s*\([^()\n]+\)", code)}
    clean = refs.copy()
    for key, ref in refs.items():
        if not re.fullmatch(r"\s*if\s*\([^()\n]+\)\s*", str(answers.get(key, ""))):
            continue
        match = re.match(r"\s*(if\s*\([^()\n]+\))\s*[\u4e00-\u9fff]", str(ref))
        if match and re.sub(r"\s+", "", match[1]) in conditions:
            clean[key] = match[1]
    return {**fill, "references": clean}


class VideoService:
    def __init__(self, settings: Settings, client: DeepSeekClient | None = None, *, system_prompt: str | None = None,
                 isolated: bool = False, source_delivery: bool = False, auto_sample_retry: bool = False,
                 explain_code: bool = False, allow_explanation_followup: bool = False):
        self.settings = settings
        self.client = client or DeepSeekClient(settings)
        self.prompt = (load_persona(settings)[0] if system_prompt is None else system_prompt) + "\n\n" + VIDEO_TASK
        self.isolated = isolated
        self.source_delivery = source_delivery
        self.auto_sample_retry = auto_sample_retry
        self.explain_code = explain_code
        self.allow_explanation_followup = allow_explanation_followup

    def audio_record(self, video_id):
        try:
            directory = video_directory(video_id, self.settings)
            record = read_audio(directory)
            record["sound_clues"] = measure_sound(directory, record["audio"])
            record['audio_warnings'] = transcript_warnings(record['audio'])
            return record
        except VideoError:
            raise
        except CorrectionError as exc:
            raise VideoError(str(exc), exc.status_code) from exc
        except ValueError as exc:
            raise VideoError("本机对白或校对记录无法读取，未重新识别。", 500) from exc

    def correct_audio(self, video_id, expected_revision, segments):
        if not UPLOAD_LOCK.acquire(blocking=False):
            raise VideoError("正在处理视频，请稍后保存校对。", 409)
        try:
            if not ANALYSIS_LOCK.acquire(blocking=False):
                raise VideoError("正在分析视频，请等待完成后再保存校对。", 409)
            try:
                directory = video_directory(video_id, self.settings)
                duration = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))["duration_seconds"]
                return save_correction(directory, expected_revision, segments, duration)
            except VideoError:
                raise
            except CorrectionError as exc:
                raise VideoError(str(exc), exc.status_code) from exc
            except ValueError as exc:
                raise VideoError("校对内容或时间顺序无效，未保存。", 400) from exc
            finally:
                ANALYSIS_LOCK.release()
        finally:
            UPLOAD_LOCK.release()

    def _prepare_audio(self, directory: Path):
        transcript = AudioTranscript(status="unavailable", message="本机音频识别已关闭，仅分析画面。")
        if self.settings.audio_enabled:
            command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("audio_extract.py")),
                       str(directory), str(self.settings.audio_model_dir.resolve()), str(self.settings.audio_cpu_threads)]
            try:
                process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=self.settings.audio_timeout_seconds,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if process.returncode == 0 and (directory / "audio.json").is_file():
                    AudioTranscript.model_validate_json((directory / "audio.json").read_text(encoding="utf-8"))
                    return
                transcript = AudioTranscript(status="failed", message="本机对白处理失败，仅分析画面；重新上传可重试。")
            except subprocess.TimeoutExpired:
                transcript = AudioTranscript(status="failed", message="本机对白处理超时，仅分析画面；重新上传可重试。")
        temporary = directory / ".audio-status.json"
        temporary.write_text(transcript.model_dump_json(), encoding="utf-8")
        os.replace(temporary, directory / "audio.json")

    def _detail_frames(self, info: VideoInfo, directory: Path, *, profile="general") -> dict[int, Path]:
        selected = select_from_directory(info.frames, directory, profile=profile)
        paths = {index: directory / f"detail-{index}.jpg" for index in selected}
        missing = [frame for frame in info.frames if frame.index in paths and not detail_path(directory, frame.index).is_file()]
        if missing and (directory / "source.mp4").is_file():
            # 一个隔离子进程单遍读取，只保存选中帧；上传和恢复不触发。
            with upload_workspace(directory) as workspace:
                (workspace / "targets.json").write_text(json.dumps([
                    {"index": frame.index, "time_seconds": frame.time_seconds} for frame in missing
                ]), encoding="utf-8")
                command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("video_details.py")),
                           str(directory), str(workspace)]
                try:
                    process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=self.settings.video_decode_timeout_seconds,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if process.returncode == 0 and all(detail_path(workspace, frame.index).is_file() for frame in missing):
                        for frame in missing:
                            metadata = adjustment_path(workspace, frame.index)
                            if metadata.is_file():
                                try:
                                    adjustment = FrameAdjustment.model_validate_json(metadata.read_bytes())
                                    if adjustment.matches(frame.time_seconds):
                                        path = adjusted_path(workspace, frame.index, adjustment.kind)
                                        os.replace(path, adjusted_path(directory, frame.index, adjustment.kind))
                                        os.replace(metadata, adjustment_path(directory, frame.index))
                                except (OSError, ValueError):
                                    logger.warning("邻近帧或锐化结果未保存，本次使用原采样时间的高清图")
                            os.replace(detail_path(workspace, frame.index), detail_path(directory, frame.index))
                    else:
                        logger.warning("原视频高清提取未完成，本次使用已有细节图")
                except subprocess.TimeoutExpired:
                    logger.warning("原视频高清提取超时，本次使用已有细节图")
        return {index: detail_path(directory, index) if detail_path(directory, index).is_file() else path
                for index, path in paths.items()}

    def _focus_details(self, info, directory, intervals, profile):
        if isinstance(intervals, tuple):
            intervals = [intervals]
        limit_ms = round(info.duration_seconds * 1000)
        if not intervals or len(intervals) > 2 or any(not valid_focus_range(item) or item[1] > limit_ms for item in intervals):
            raise VideoError("请指定视频时长内、最长 5 秒的重点区间，例如“重点看 3–5 秒”。", 422)
        if not (directory / "source.mp4").is_file():
            raise VideoError("重点区间需要原视频，请重新上传。", 404)
        with upload_workspace(directory) as workspace:
            payload = {"interval": intervals[0], "profile": profile} if len(intervals) == 1 else {"intervals": intervals, "profile": profile}
            (workspace / "focus.json").write_text(json.dumps(payload), encoding="utf-8")
            command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("video_focus.py")),
                       str(directory), str(workspace)]
            try:
                process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=self.settings.video_decode_timeout_seconds,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired as exc:
                raise VideoError("重点区间抽帧超时，请缩短区间再试。", 503) from exc
            if process.returncode != 0:
                raise VideoError("重点区间抽帧失败，请检查原视频能否播放。", 422)
            times = json.loads((workspace / "focus-result.json").read_text(encoding="utf-8"))
            if not times:
                raise VideoError("这个区间没有可用画面，请适当扩大区间。", 422)
            if (not isinstance(times, list) or len(times) > MAX_DETAIL_FRAMES
                    or any(type(time) is not int or not any(start <= time <= end for start, end in intervals) for time in times)
                    or len(set(times)) != len(times)):
                raise VideoError("重点区间画面记录无效。", 503)
            original = {round(frame.time_seconds * 1000): frame.index for frame in info.frames}
            focus_frames = {original.get(time, MAX_SAMPLES + offset): time for offset, time in enumerate(times)}
            paths = {}
            for index, time in focus_frames.items():
                path = focus_path(directory, time)
                if not path.is_file():
                    os.replace(focus_path(workspace, time), path)
                paths[index] = path
        if len(intervals) == 1:
            selection = DetailSelection(profile=profile, frame_indices=sorted(paths), source_indices=sorted(paths),
                                        focus_range_ms=intervals[0], focus_frames=focus_frames)
        else:
            selection = DetailSelection(profile=profile, frame_indices=sorted(paths), source_indices=sorted(paths),
                                        focus_ranges_ms=intervals, focus_frames=focus_frames)
        return selection, paths

    def _observe(self, info: VideoInfo, caption: str = "", history: list[dict] | None = None, memory_text: str = "", inspect: bool = False, debug_code: bool = False, *, auto_task: bool = False, reread: bool = False, reread_text: bool = False, focus_override: tuple[int, int] | list[tuple[int, int]] | None = None, supplemental: list[dict] | None = None, allow_delivery_retry: bool = True, prior_answers: dict[int, str] | None = None, prior_semicolons=None) -> VideoAnswer:
        directory = video_directory(info.video_id, self.settings)
        short_video = info.duration_seconds <= SHORT_VIDEO_SECONDS
        parts = [{"type": "text", "text": "图号@原视频秒，区间是重复图的采样点，不代表连续动作。"}]
        question = caption
        if auto_task:
            speech = trusted_transcript(info.audio, transcript_warnings(info.audio))
            question = " ".join(segment.text + (" " + segment.retry.text if segment.retry else "")
                                for segment in speech.segments)
        delivery = self.source_delivery and not inspect and not debug_code
        visible_task = delivery and points_to_visible_task(caption)
        reading = reread_text or visible_task or (not inspect and not debug_code and wants_text_detail(question))
        raw_interval = focus_override if reread else parse_focus_range(caption)
        intervals = (list(raw_interval) if isinstance(raw_interval, list)
                     else [raw_interval] if raw_interval else [])
        interval = intervals[0] if len(intervals) == 1 else None
        profile = "text" if reading or debug_code or (intervals and not reread) else "general"
        use_detail = inspect or debug_code or reread or visible_task or (reading and READ_AGAIN.search(caption))
        overview = delivery and self.explain_code and not (reread or intervals or READ_AGAIN.search(caption))
        previous = {}
        if overview:
            from app.services.mistake_memory import previous_video_reading
            previous = previous_video_reading(self.settings, info.video_id)
        if overview and not short_video:
            selection = DetailSelection(profile="text", frame_indices=[])
            detailed = {}
        elif short_video:
            if intervals:
                selection, focus_paths = self._focus_details(info, directory, intervals, profile)
                # 短片显式重点区间复核：保留原有每秒 1280 清晰图，同时并入 0.5 秒局部原片帧。
                detailed = {frame.index: path for frame in info.frames
                            if (path := directory / f"detail-{frame.index}.jpg").is_file()}
                detailed.update(focus_paths)
                if reread and self.explain_code:
                    detailed = focus_paths
            else:
                selection = DetailSelection(profile=profile, frame_indices=[])
                # 上传时已有按原宽高比缩放到长边最多 1280 的时序帧，不做第二次抽帧。
                detailed = {frame.index: path for frame in info.frames
                            if (path := directory / f"detail-{frame.index}.jpg").is_file()}
        elif intervals:
            try:
                selection, detailed = self._focus_details(info, directory, intervals, profile)
            except (OSError, ValueError) as exc:
                if not reread:
                    raise
                logger.info("局部高清抽帧不可用，改用全片高清候选 error=%s", type(exc).__name__)
                intervals = []
                interval = None
        if not overview and not short_video and not intervals:
            detailed = self._detail_frames(info, directory, profile=profile) if use_detail else {}
            selection = DetailSelection(profile=profile, frame_indices=sorted(detailed),
                source_indices=sorted(index for index, path in detailed.items() if path == detail_path(directory, index)))
            for frame in info.frames:
                if frame.index not in selection.source_indices:
                    continue
                try:
                    adjustment = FrameAdjustment.model_validate_json(adjustment_path(directory, frame.index).read_bytes())
                    path = adjusted_path(directory, frame.index, adjustment.kind)
                    if adjustment.matches(frame.time_seconds) and adjustment.time_seconds <= info.duration_seconds and path.is_file():
                        selection.adjustments[frame.index] = adjustment
                        detailed[frame.index] = path
                except (OSError, ValueError):
                    continue
        if reread and not detailed:
            raise VideoError("原视频没有可用于复核的高清画面。", 422)
        frames = selection.evidence_frames(info.frames)
        if short_video and info.sampling_policy != "one_second":
            # 旧素材保留原图号与证据，只从已存采样点里恢复约每秒一张和末帧。
            samples = sorted((time, frame.index) for frame in frames for time in frame.seen_at)
            last_index = samples[-1][1]
            picked, target = {last_index}, 0
            for time, index in samples:
                if time + 0.001 >= target:
                    picked.add(index)
                    target = int(time + 0.001) + 1
            frames = [frame for frame in frames if frame.index in picked]
        if intervals:
            frames.sort(key=lambda frame: frame.time_seconds)
        for frame in frames:
            high = frame.index in detailed
            adjustment = selection.adjustments.get(frame.index)
            label = " 高清候选（不保证可读）" if high and not short_video else ""
            if adjustment and adjustment.kind == "enhanced":
                label = " 轻度锐化辅助图，无法确认的字符标待确认"
            if frame.index in selection.focus_frames:
                label = " 重点区间原始高清画面"
            parts.append({"type": "text", "text": f"{frame.index}@{compact_times(frame.seen_at, info.sample_interval_seconds)}{label}"})
            path = detailed[frame.index] if high else directory / f"frame-{frame.index}.jpg"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded, "detail": "high" if high else "low"}})
        prompt = self.prompt
        if delivery and self.explain_code:
            prompt = prompt.replace('"reply":"回应"', '"fill":null,"reply":"完整讲解交付"')
        parts.append({"type": "text", "text": audio_prompt(info.audio, frames)})
        if info.sound_clues:
            parts.append({"type": "text", "text": sound_prompt(info.sound_clues)})
        prompt = task_prompt(prompt, audio_task=AUDIO_TASK if info.audio.status == 'ready' else '',
                             comparison_task=COMPARISON_TASK if inspect and not debug_code else '', debug_code=debug_code)
        if reading:
            prompt += "\n" + READING_TASK
        if auto_task:
            prompt += "\n" + AUTO_VIDEO_TASK
        if intervals:
            ranges_text = "、".join(f"{s / 1000:g}–{e / 1000:g} 秒" for s, e in intervals)
            prompt += f"\n本轮优先分析 {ranges_text}。引用重点画面时使用随图提供的编号和实际时间，无法辨认的字符请明确标注。"
        if delivery:
            prompt += "\n" + CODE_DELIVERY_TASK + "\n" + INLINE_DATA_TASK + "\n" + SCREEN_RULES_TASK
            if self.explain_code:
                prompt += "\n" + CODE_EXPLANATION_TASK
                from app.services.photo_fill import SLOT_CONTEXT_TASK
                from app.services.mistake_stats import history_prompt
                prompt += VIDEO_FILL_TASK + SLOT_CONTEXT_TASK + history_prompt(self.settings)
        visual_task = SHORT_VIDEO_TASK if short_video else VISUAL_REREAD_TASK if reread else VISUAL_REVIEW_TASK
        if overview and not short_video:
            visual_task = VISUAL_REVIEW_TASK
        elif self.explain_code and reread:
            visual_task = VISUAL_REREAD_TASK
        prompt += "\n" + visual_task
        if caption:
            parts.append({"type": "text", "text": caption})
        if supplemental:
            parts.append({"type": "text", "text": "以下是同话题的补充图片，用于核对原视频中的关键信息。"
                          "observations.frame_index 只引用前面标有图号与秒数的原片画面。"})
            parts.extend(supplemental)
        if (short_video or use_detail) and not detailed:
            prompt += "\n本轮只有概览图，请依据可见内容作答。"
        if delivery and self.explain_code:
            if not short_video:
                parts.append({"type": "text", "text": "滚动 C 题逐个核对行尾编号，已填的声明行也要记录。"
                              "连续自增自减语句先按行号分别抄写，沿标号所在行水平向左读取变量和运算符，勿复制上一行。"
                              "观察写空号和反引号内的完整原句。条件只挖括号内部，模板保留 if/while、括号和花括号。"
                              "若整行挖空，原答和参考都要保留整句。"})
            if previous:
                parts.append({"type":"text","text":"本机有同一录屏的识读记录。本轮仍需独立逐帧转写，"
                              "特别留意常量和整行语句末尾的分号。请对照画面，不要推断学生本意。"})
            if prior_answers:
                parts.append({"type":"text","text":"已核对的原答数据，保持不变，其余空位请从高清帧重新抄录：" +
                              json.dumps(prior_answers, ensure_ascii=False)})
            parts.append({"type": "text", "text":
                '录屏若有填空标号，请务必在 reply 之前先给出根对象中的 "fill":'
                '已作答行尾单号题用 {"language":"c","visible_ids":[1],"raw_source":["原始代码 // 填空题①"],'
                '"references":{"1":"修正后的整行代码"},"uncertain":[]}。Python 保留 # 填空题① 和原始缩进。'
                '保留所有空外代码和原标号，每个编号只出现一次。不要另写 template 和 answers，由本机从原码提取。'
                '仅空白、行内挖空或同行多空改用 template，按范围以 /*[1]*/ 或 ___1___ 替换原答，'
                'answers 和 references 均只写同范围片段，空白处省略原答，保留空外运算符和分号。'
                '逐行比较块头与下一行左边界，若与 else: 同列也要照抄，不能补缩进。编号键必须用双引号。'
                'Python 的 reply 在完整源码后紧跟 ```visionsoul-cases 代码块，内含 JSON 数组，每项 name、stdin、expected 均为字符串。'
                '题意清单用根字段 checklist 对象（输入来源与字段、字段分隔符、输入样例结构、异常与边界规则、计算与统计口径、输出格式要求），reply 内不重复写 [题意核对]。输入样例结构写“题干：”加具体结构，分隔符只填实际名称。'
                '修正版严格按模板代入参考，不改空外语句。'
                '仅非填空题写 fill:null。按注释独立解题，注意正数不含零、偶数余数为零、升序与降序比较方向。'
                'C 填空题 reply 源码只代入 references，原答保留在 fill。标准输入必附 visionsoul-cases，按题意独立计算 expected，单个整数的字段分隔符写空白。'
                'contexts各键之间用逗号。计数器每命中一次加一，核对修正版更新方向；填空行若包含赋值运算符，应把运算符纳入空位。'
                '条件空若保留两侧操作数，原答和参考均只写运算符。带标号的复合赋值整句设空，保留原运算符。自测逐字符、逐元素核算，确认最值和输出顺序。'
                '逐字核对题头列举的输出项顺序，按该顺序逐行计算，禁止根据错答倒推或调换题意。行尾标号对应的原语句与观察记录必须相符。'
                '禁止在 reply 中写 [图片填空] 或嵌套 JSON 骨架。template 可用逐行字符串数组，保留引号和转义。'
                'fill 内增加 "contexts":{"1":"中文上下文分析"}，不嵌套数组或对象。严格输出单个合法 JSON，'
                '字符串内双引号、反斜线必须转义，检查 contexts 和 fill 闭合后再写 reply。'
                '滚动录屏按前后帧重叠行拼接，逐空抄录原答，读不清只标该空 uncertain。'})
        messages = [{"role": "system", "content": prompt},
            *([{"role":"user","content":memory_text}] if memory_text else []), *(history or []),
            {"role": "user", "content": parts}]
        max_tokens = self.settings.code_max_tokens if delivery else self.settings.video_max_tokens
        reply = self.client.complete(messages, json_mode=True, max_tokens=max_tokens)
        stage = "json"
        retried = False

        def log_failure(error, model_reply):
            report, message = result_failure(error, model_reply, self.settings.video_storage_dir.parent, stage)
            logger.warning("视频分析校验失败 id=%s stage=%s reason=%s fields=%s chars=%s",
                           report["id"], report["stage"], report["reason"], report["fields"], report["output_chars"])
            return message.replace("不会自动重试。", "本轮已重试一次。") if retried else message

        conflict_frames = set()
        semicolons = set(prior_semicolons or ())
        def decode_content(model_reply, prior_checklist=None):
            conflict_frames.clear()
            nonlocal stage
            stage = "json"
            try:
                if model_reply.truncated:
                    if delivery:
                        raise CodeOutputTruncated()
                    raise ValueError("truncated")
                raw = decode_video_result(model_reply.answer, video_fill=delivery and self.explain_code)
                if delivery and isinstance(raw.get("reply"), str):
                    if self.explain_code:
                        from app.services.source_files import strip_repeated_checklist
                        fallback = prior_checklist if raw.get("fill") and "[题意核对]" not in raw["reply"] else None
                        raw["reply"] = _video_checklist(
                            strip_repeated_checklist(raw["reply"].replace("\r\n", "\n")), raw.pop("checklist", fallback),
                            fill_delivery=bool(raw.get("fill")))
                        fill = raw.pop("fill", None)
                        contexts = raw.pop("contexts", None)
                        raw.pop("comparison", None)  # Only explicit comparison requests use this field.
                        if isinstance(fill, str):
                            try:
                                fill = json.loads(fill, strict=False)
                            except ValueError:
                                fill = None
                        if isinstance(fill, dict) and fill:
                            if isinstance(contexts, dict):
                                fill.setdefault("contexts", contexts)
                            if isinstance(fill.get("template"), list) and all(isinstance(s, str) for s in fill["template"]):
                                fill["template"] = "\n".join(fill["template"])
                            fill = _video_fill_record(fill, raw["reply"])
                            fill = _preserve_video_semicolons(fill, semicolons)
                            fill = _video_slot_boundaries(fill)
                            if not short_video:
                                fill = _bind_scrolling_c_slots(fill, raw.get("observations"), raw["reply"])
                            fill = _align_video_conditions(fill, raw["reply"])
                            fill = _video_raw_answers(fill)
                            fill, conflicts = _video_slot_check(fill, raw.get("observations"), prior_answers,
                                                                previous if fill.get("language") == "c" else None)
                            fill = _expand_video_updates(fill, raw["reply"])
                            fill = _video_transcript(fill, raw.get("summary"), raw.get("observations"), raw["reply"],
                                                     frame_paths=[directory / f"frame-{f.index}.jpg" for f in frames
                                                                  if f.index < len(info.frames)])
                            if "observations" in raw:
                                raw["observations"] = _split_fill_observations(raw["observations"])
                            conflict_frames.update(conflicts)
                            if not self.allow_explanation_followup:
                                raw["reply"] = _recover_video_followup(raw["reply"], fill)
                            if "observations" not in raw and has_source_and_sample(raw["reply"]):
                                raw["observations"] = []
                            # Preserve strict validation of observations and required fields.
                            # Ignore only unrelated root metadata for a complete fill delivery.
                            if ((fill.get("raw_source") or (isinstance(fill.get("answers"), dict) and fill.get("template")))
                                    and not any(k in raw and raw[k] != fill.get(k)
                                                for k in ("answers", "references", "template", "uncertain", "language"))):
                                raw = {key: value for key, value in raw.items() if key in VideoContent.model_fields}
                            # A duplicate embedded JSON block can lose C string escaping.
                            # Prefer the structured root without copying its broken twin.
                            if raw["reply"].lstrip().startswith("[图片填空]") and "[题意核对]" in raw["reply"]:
                                raw["reply"] = raw["reply"][raw["reply"].index("[题意核对]"):]
                            raw["reply"] = "[图片填空]" + json.dumps(fill, ensure_ascii=False) + "\n" + raw["reply"]
                    if len(raw["reply"]) > MAX_CODE_REPLY_CHARS:
                        raise CodeOutputTruncated()
                    check_code_output(raw["reply"])
            except CodeOutputTruncated as exc:
                raise CodeOutputTruncated(log_failure(exc, model_reply)) from exc
            raw = sanitize_video_result(raw, preserve_reply=delivery)
            stage = "schema"
            return VideoContent.model_validate(raw)

        def retry_reply(reminder, prior_checklist=None):
            nonlocal retried, reply
            retried = True
            first_usage = reply.usage
            try:
                reply = self.client.complete(
                    [{**messages[0], "content": prompt + "\n" + reminder}, *messages[1:]],
                    json_mode=True, max_tokens=max_tokens)
            except DeepSeekError as retry_error:
                logger.warning("视频交付重试失败 first_usage=%s status=%s", first_usage, retry_error.status_code)
                raise DeepSeekError(f"{retry_error} 本轮已重试一次，首次分析可能已有用量。", retry_error.status_code) from retry_error
            logger.info("视频交付重试用量 first=%s retry=%s", first_usage, reply.usage)
            reply = reply.model_copy(update={"usage": add_usage(first_usage, reply.usage)})
            return decode_content(reply, prior_checklist)

        try:
            try:
                content = decode_content(reply)
            except ValidationError as exc:
                errors = exc.errors(include_input=False, include_context=False, include_url=False)
                retryable = all(len(item["loc"]) == 1 and item["loc"][0] not in {"answer", "code", "language"}
                                and item["type"] in {"extra_forbidden", "missing"}
                                for item in errors)
                if not delivery or reread or not retryable:
                    raise
                reminder = ("上次 JSON 根字段不符合要求。按原始任务与画面重新生成；必须包含 observations、summary 和 reply，"
                            "仅使用规定字段。看不清可明确说明，不补造画面或对白依据。")
                content = retry_reply(reminder)
            review_pending, proposed_range = visual_review_request(content.reply, question)
            confirmed = {}
            def needs_fill_review(content):
                confirmed.clear()
                from app.services.photo_fill import extract_photo_fill, looks_like_missing_photo_fill
                _, draft, detected = extract_photo_fill(content.reply, video=True)
                if draft and not draft.blocked and (suspect := _suspect_video_slots(draft)):
                    confirmed.update({n: a for n, a in draft.answers.items() if n not in suspect})
                    for obs in content.observations:
                        if any(int(m[1]) in suspect for m in _OBSERVED_SLOT.finditer(obs.description)):
                            conflict_frames.add(obs.frame_index)
                    return True
                if draft and not draft.blocked:
                    confirmed.update({n:v for n,v in draft.answers.items() if n not in draft.uncertain})
                missing_fill = not detected and ("填空" in content.summary or looks_like_missing_photo_fill(content.reply, question))
                return missing_fill or (detected and (not draft or bool(draft.problem) or bool(draft.uncertain)))

            fill_review = overview and not review_pending and needs_fill_review(content)
            review_pending |= fill_review
            if delivery and allow_delivery_retry and not retried and not review_pending:
                if self.explain_code:
                    check_samples_flag = self.auto_sample_retry and not file_example_needed(content.reply)
                    problem = explanation_delivery_problem(content.reply, question,
                        allow_followup=self.allow_explanation_followup,
                        check_samples=check_samples_flag)
                    if problem:
                        first_content = content
                        first_prof = _explain_delivery_profile(
                            first_content.reply, question,
                            allow_followup=self.allow_explanation_followup,
                            check_samples=check_samples_flag,
                        )
                        try:
                            candidate_content = retry_reply(explanation_retry(problem), parse_task_checklist(content.reply))
                        except CodeOutputTruncated:
                            if first_prof["usable_delivery"]:
                                note = f"重试触发截断（原重试原因：{problem}），已保留前一轮有效交付。"
                                first_content.evidence_notes = [*first_content.evidence_notes, note][:8]
                                content = first_content
                            else:
                                raise
                        except (DeepSeekError, ValueError):
                            if first_prof["usable_delivery"]:
                                note = f"重试失败（原重试原因：{problem}），已保留前一轮有效交付。"
                                first_content.evidence_notes = [*first_content.evidence_notes, note][:8]
                                content = first_content
                            else:
                                raise
                        else:
                            retry_check_samples = self.auto_sample_retry and not file_example_needed(candidate_content.reply)
                            retry_prof = _explain_delivery_profile(
                                candidate_content.reply, question,
                                allow_followup=self.allow_explanation_followup,
                                check_samples=retry_check_samples,
                            )
                            if _should_keep_prior_delivery(first_prof, retry_prof, is_reread=False):
                                degrade = retry_prof["hard_problem"] or retry_prof["strict_problem"] or "填空骨架完整度下降"
                                note = f"重试结果质量下降（{degrade}），已保留前一轮有效交付。"
                                first_content.evidence_notes = [*first_content.evidence_notes, note][:8]
                                content = first_content
                            else:
                                content = candidate_content
                elif incomplete_code_reply(content.reply, caption, video_evidence=content.summary if auto_task else ""):
                    first_content = content
                    try:
                        content = retry_reply(
                            "编程任务需要实际交付。点击开始分析已同意本轮交付，不需再询问是否生成。"
                            "题面足够时，在 reply 中写入文件名声明和一份完整可运行的源码。"
                            "缺少会改变结果的关键条件时，只问具体缺项。"
                            "若程序需要输入，附带至少一组非空的 visionsoul-cases 自测样例。")
                    except CodeOutputTruncated:
                        raise
                    except (DeepSeekError, ValueError):
                        content = first_content
                elif (not reread and self.auto_sample_retry and not file_example_needed(content.reply)
                      and missing_input_sample(content.reply, question)):
                    first_content = content
                    try:
                        content = retry_reply(INPUT_SAMPLE_RETRY)
                    except CodeOutputTruncated:
                        raise
                    except (DeepSeekError, ValueError):
                        content = first_content
                    else:
                        if not ((parse_task_checklist(content.reply) and has_source_and_sample(content.reply, question))
                                or visual_review_request(content.reply, question)[0]):
                            content = first_content
                if retried:
                    review_pending, proposed_range = visual_review_request(content.reply, question)
                    fill_review = overview and not review_pending and needs_fill_review(content)
                    review_pending |= fill_review
            if review_pending:
                if fill_review and not proposed_range:
                    times = {f.index: round(f.time_seconds * 1000) for f in frames}
                    # Prefer the completed answer section over earlier blank templates.
                    answer_times = [times[o.frame_index] for o in content.observations
                                    if o.frame_index in times and ("原答" in o.description or
                                        re.search(r"填空[①-⑳0-9].{0,8}为", o.description))
                                    and not re.search("空白|未填", o.description)]
                    slots = answer_times or [times[i] for i in conflict_frames if i in times] or [
                             times[o.frame_index] for o in content.observations if o.frame_index in times
                             and re.search(r"空(?:位|题)?\s*\[?\d", " ".join([*o.keywords, o.description]))]
                    if slots and max(slots) - min(slots) <= 5000:
                        start = max(0, max(slots) - 5000, min(slots) - 1000)
                        proposed_range = (start, min(start + 5000, round(info.duration_seconds * 1000)))
                focus_list = review_intervals(proposed_range, content.observations, frames, info.duration_seconds,
                                              clue=content.reply + question)
                focus = focus_list[0] if len(focus_list) == 1 else (focus_list or None)
                # 交付或结构重试仍查看了同一组图片；视觉复核则使用新证据。
                if (overview or not short_video) and not reread and (not detailed or (focus_list and focus_list != intervals)):
                    try:
                        reviewed = self._observe(info, caption, history, memory_text, inspect=inspect,
                                                 debug_code=debug_code, auto_task=auto_task, reread=True,
                                                 reread_text=reading or wants_text_detail(content.summary + content.reply),
                                                 focus_override=focus, supplemental=supplemental,
                                                 allow_delivery_retry=allow_delivery_retry and not retried,
                                                 prior_answers=confirmed or None, prior_semicolons=semicolons)
                    except CodeOutputTruncated:
                        raise
                    except (DeepSeekError, VideoError, OSError) as exc:
                        if self.explain_code and fill_review:
                            content.reply = _unverified_video_reply(content.reply, confirmed)
                        logger.warning("视频自动高清复核未完成 error=%s", type(exc).__name__)
                    else:
                        if self.explain_code:
                            first_prof = _explain_delivery_profile(
                                content.reply, question,
                                allow_followup=self.allow_explanation_followup,
                                check_samples=self.auto_sample_retry and not file_example_needed(content.reply),
                            )
                            rev_prof = _explain_delivery_profile(
                                reviewed.reply, question,
                                allow_followup=self.allow_explanation_followup,
                                check_samples=self.auto_sample_retry and not file_example_needed(reviewed.reply),
                            )
                            lost_slots = (first_prof["usable_delivery"] and first_prof["fill_usable"]
                                          and confirmed and rev_prof["confirmed_slots"] < len(confirmed))
                            if lost_slots and rev_prof["usable_delivery"]:
                                retained = _unverified_video_reply(content.reply, confirmed, reviewed.reply)
                                retained_prof = _explain_delivery_profile(
                                    retained, question, allow_followup=self.allow_explanation_followup,
                                    check_samples=self.auto_sample_retry and not file_example_needed(retained))
                                lost_slots = retained_prof["confirmed_slots"] > rev_prof["confirmed_slots"]
                            if lost_slots or _should_keep_prior_delivery(first_prof, rev_prof, is_reread=True):
                                degrade = rev_prof["hard_problem"] or ("复核缺少原答" if lost_slots else "复核未返回完整可用源码")
                                content.evidence_notes = [*content.evidence_notes, f"高清复核结果质量下降（{degrade}），已保留首轮有效交付。"][:8]
                                reply = reply.model_copy(update={"usage": add_usage(reply.usage, reviewed.usage)})
                                # Keep runnable code, but do not grade an unconfirmed earlier transcription.
                                if first_prof["fill_detected"]:
                                    content.reply = _unverified_video_reply(content.reply, confirmed, reviewed.reply)
                                review_pending = False
                            else:
                                return reviewed.model_copy(update={"usage": add_usage(reply.usage, reviewed.usage)})
                        else:
                            return reviewed.model_copy(update={"usage": add_usage(reply.usage, reviewed.usage)})
                if review_pending and not (overview and has_source_and_sample(content.reply)):
                    content.reply = visual_clarification(content.reply, focus or intervals or interval)
            stage = "evidence"
            normalized_links, auto_notes = normalize_model_links(content.audio_links, info.audio, frames)
            content.audio_links = normalized_links
            # 保留模型自己写的依据说明，再把本机校验产生的说明追加在后面。
            content.evidence_notes = list(content.evidence_notes) + auto_notes
            if transcript_warnings(info.audio):
                content.evidence_notes.append('部分自动转写待校对，分析已遮蔽异常文字；可回听并校对白。')
            if len(content.audio_links) > 4:
                content.evidence_notes.append(f"已保存{len(content.audio_links)}条音画依据，页面默认展示前4条，其余可展开。")
            # evidence_notes 上限 8 条，保留最前面的关键提示，避免写回时超限。
            content.evidence_notes = content.evidence_notes[:8]
            if debug_code and content.code_debug is None and not review_pending:
                raise ValueError('missing code debug report')
            if inspect and not debug_code and content.comparison is None and not review_pending:
                raise ValueError("missing comparison")
            frame_times = {frame.index: frame.time_seconds for frame in frames}
            if content.comparison:
                content.comparison.check_references(frame_times.keys())
            if content.code_debug:
                content.code_debug.check_references(frame_times.keys())
            indices = [item.frame_index for item in content.observations]
            # 一帧可以有主体、背景等多条不同观察；只拒绝不存在的图号。
            if any(index not in frame_times for index in indices):
                raise ValueError("unknown frame")
            for observation in content.observations:
                if any(not keyword.strip() or len(keyword) > 24 for keyword in observation.keywords):
                    raise ValueError("invalid keyword")
            content.observations.sort(key=lambda item: frame_times[item.frame_index])
            merged = []
            for observation in content.observations:
                signature = (set(observation.keywords), observation.description, observation.uncertain)
                if merged and signature == (set(merged[-1].keywords), merged[-1].description, merged[-1].uncertain):
                    continue
                merged.append(observation)
            content.observations = merged
        except ValueError as exc:
            raise DeepSeekError(log_failure(exc, reply), 502) from exc
        payload = content.model_dump()
        payload["detail_selection"] = selection.model_dump()
        debug_answer = debug_reply(content.code_debug, frames) if debug_code and content.code_debug and not review_pending else content.reply
        payload["reply"] = add_time_citations(debug_answer, caption, info.audio, content.audio_links)
        return VideoAnswer(**payload, video_id=info.video_id, model=reply.model, usage=reply.usage, audio_revision=info.audio_revision)

    @staticmethod
    def _snapshot(info: VideoInfo, result: VideoEvidence) -> dict:
        evidence = result.detail_selection.evidence_frames(info.frames) if result.detail_selection else info.frames
        frames = {frame.index: frame for frame in evidence}
        return {"video_id": info.video_id, "duration_seconds": info.duration_seconds, "summary": result.summary,
                "observations": [{**row.model_dump(), "time_seconds": frames[row.frame_index].time_seconds}
                                 for row in result.observations],
                "comparison": result.comparison.model_dump() if result.comparison else None,
                "audio": info.audio.model_dump(), "audio_links": [row.model_dump() for row in result.audio_links],
                "evidence_notes": result.evidence_notes,
                "code_debug": result.code_debug.model_dump() if result.code_debug else None,
                "detail_selection": result.detail_selection.model_dump(mode="json") if result.detail_selection else None,
                "audio_warnings": transcript_warnings(info.audio),
                "analysis_audio_revision": info.audio_revision, "analysis_stale": False, "sound_clues": info.sound_clues}

    def inspect(self, video_id: str, message: str, history: list[dict], memory_text: str = "", *, debug_code: bool = False):
        """显式重新读画面，一次请求完成辨识、比对和接话；结果只随当前话题保存。"""
        if not ANALYSIS_LOCK.acquire(blocking=False):
            raise VideoError("已有视频正在观察，请稍等后再发送。",409)
        try:
            info = self.info(video_id)
            answer = self._observe(info,message,history,memory_text,inspect=not debug_code,debug_code=debug_code)
            return self._snapshot(info,answer), ModelReply(answer=answer.reply,model=answer.model,usage=answer.usage)
        finally:
            ANALYSIS_LOCK.release()

    def read_text(self, video_id: str, message: str, history: list[dict], memory_text: str = "", *,
                  supplemental: list[dict] | None = None):
        """用户新提出读题请求时，重看同一素材。"""
        if not ANALYSIS_LOCK.acquire(blocking=False):
            raise VideoError("已有视频正在观察，请稍等后再发送。", 409)
        try:
            info = self.info(video_id)
            answer = self._observe(info, message, history, memory_text, supplemental=supplemental)
            return self._snapshot(info, answer), ModelReply(answer=answer.reply, model=answer.model, usage=answer.usage)
        finally:
            ANALYSIS_LOCK.release()

    def start_conversation(self, video_id: str, message: str, history: list[dict], memory_text: str = "", *,
                           supplemental: list[dict] | None = None) -> tuple[dict, ModelReply | None]:
        """首次分析先看概览，按需复核；已有观察时用保存的证据接话。"""
        info = self.info(video_id)
        if not message or supplemental or self.isolated or wants_text_detail(message) or parse_focus_range(message) is not None:
            # 新空间的分析只随当前话题保存，不跨话题复用可能混入配文/角色记忆的综合观察。
            if not ANALYSIS_LOCK.acquire(blocking=False):
                raise VideoError("已有视频正在观察，请稍等后再发送。", 409)
            try:
                answer = self._observe(info, message, history, memory_text, auto_task=not message, supplemental=supplemental)
                return self._snapshot(info, answer), ModelReply(answer=answer.reply, model=answer.model, usage=answer.usage)
            finally:
                ANALYSIS_LOCK.release()
        directory = video_directory(video_id, self.settings)
        evidence_path = self._cache_path(directory).with_suffix(".evidence.json")

        def available():
            cached = self._cached(directory)
            if cached:
                return self._snapshot(info, cached)
            if evidence_path.is_file():
                try:
                    content = VideoEvidence.model_validate_json(evidence_path.read_text(encoding="utf-8"))
                    frames = content.detail_selection.evidence_frames(info.frames) if content.detail_selection else info.frames
                    indices = {frame.index for frame in frames}
                    if any(row.frame_index not in indices for row in content.observations):
                        raise ValueError("unknown frame")
                    validate_links(content.audio_links, info.audio, frames)
                    return self._snapshot(info, content)
                except ValueError as exc:
                    raise VideoError("保存的视频观察无法读取，不会自动重新付费分析。", 500) from exc
            return None

        snapshot = available()
        if snapshot:
            return snapshot, None
        # 校对后新建话题也不悄悄重读图片：先沿用旧视觉观察并标旧综合报告。
        if info.audio_revision:
            prior_paths = sorted(directory.glob("analysis-*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
            for path in prior_paths[:32]:
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    old_revision = payload.get("audio_revision", 0)
                    if old_revision >= info.audio_revision:
                        continue
                    evidence = VideoEvidence.model_validate({key: payload[key] for key in (
                        "observations", "summary", "comparison", "detail_selection",
                    ) if key in payload})
                    frames = evidence.detail_selection.evidence_frames(info.frames) if evidence.detail_selection else info.frames
                    indices = {frame.index for frame in frames}
                    if any(row.frame_index not in indices for row in evidence.observations):
                        continue
                    snapshot = self._snapshot(info, evidence)
                    snapshot["analysis_audio_revision"] = old_revision
                    return current_context(snapshot, info.audio, info.audio_revision, info.sound_clues), None
                except (ValueError, KeyError):
                    continue
            if prior_paths:
                raise VideoError("旧观察暂不可复用，请检查本机记录；不会自动重读图片。", 500)
        if not ANALYSIS_LOCK.acquire(blocking=False):
            raise VideoError("已有视频正在观察，请稍等后再发送。", 409)
        try:
            info = self.info(video_id)
            # 等待请求锁前若其他话题已完成，只取事实，不复用对另一个用户消息的回应。
            snapshot = available()
            if snapshot:
                return snapshot, None
            answer = self._observe(info,message,history,memory_text)
            snapshot = self._snapshot(info, answer)
            # 只缓存视觉事实，不把针对这一条消息的个性回应带进其他话题。
            evidence = {"observations": [row.model_dump() for row in answer.observations],
                        "summary": answer.summary, "audio_links": [row.model_dump() for row in answer.audio_links],
                        "evidence_notes": answer.evidence_notes,
                        "detail_selection": answer.detail_selection.model_dump(mode="json") if answer.detail_selection else None}
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, prefix=".evidence-", delete=False) as output:
                    temporary = Path(output.name)
                    json.dump(evidence, output, ensure_ascii=False)
                os.replace(temporary, evidence_path)
            except OSError:
                # 已完成模型回复优先入聊天事务；附加事实缓存失败不能诱导再次付费。
                logger.warning("视频观察复用缓存暂未保存；本轮仍由聊天记录保存")
            finally:
                if temporary:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        logger.warning("视频观察临时缓存待后续清理")
            return snapshot, ModelReply(answer=answer.reply, model=answer.model, usage=answer.usage)
        finally:
            ANALYSIS_LOCK.release()

    def _cache_path(self, directory: Path) -> Path:
        # 密钥不参与指纹；提示/输出预算/抽帧记录变化时不会误用旧结果。
        manifest = (directory / "manifest.json").read_text(encoding="utf-8")
        pipeline = json.loads(manifest).get("pipeline_version", PIPELINE_VERSION)
        # 旧采样缓存沿用旧指纹；新音频缓存内容及任务提示参与新版本指纹。
        audio = ((directory / "audio.json").read_text(encoding="utf-8") + AUDIO_TASK) if pipeline == PIPELINE_VERSION and (directory / "audio.json").is_file() else ""
        if (directory / "audio-corrections.json").is_file():
            audio += (directory / "audio-corrections.json").read_text(encoding="utf-8")
        policy = AUTO_REVIEW_VERSION if pipeline == PIPELINE_VERSION else ""
        fingerprint = hashlib.sha256((pipeline + policy + self.prompt + self.settings.deepseek_model
            + str(self.settings.video_max_tokens) + manifest + audio).encode()).hexdigest()[:24]
        return directory / f"analysis-{fingerprint}.json"

    def _cached(self, directory: Path) -> VideoAnswer | None:
        path = self._cache_path(directory)
        if not path.is_file():
            return None
        try:
            answer = VideoAnswer.model_validate_json(path.read_text(encoding="utf-8"))
            manifest=json.loads((directory/"manifest.json").read_text(encoding="utf-8"))
            transcript = read_audio(directory)["audio"]
            frames = [SampleFrame(**{**frame, "url": ""}) for frame in manifest["frames"]]
            if answer.detail_selection:
                frames = answer.detail_selection.evidence_frames(frames)
            validate_links(answer.audio_links, transcript, frames)
            frame_indices = {frame.index for frame in frames}
            if any(row.frame_index not in frame_indices for row in answer.observations):
                raise ValueError("unknown frame")
            if answer.comparison:
                answer.comparison.check_references(frame_indices)
            if answer.code_debug:
                answer.code_debug.check_references(frame_indices)
            return answer.model_copy(update={"cached": True})
        except (ValueError, OSError) as exc:
            # 缓存损坏时不静默重新付费，要求人工处理。
            raise VideoError("已保存的分析结果无法读取，请检查本机存储。", 500) from exc

    def info(self, video_id: str) -> VideoInfo:
        directory = video_directory(video_id, self.settings)
        try:
            data = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if data.get("pipeline_version") not in {PIPELINE_VERSION, LEGACY_PIPELINE, LEGACY_HALF_PIPELINE}:
                raise VideoError("采样策略已更新，请重新选择原视频，生成整段均匀采样的画面。旧视频和结果仍保存在本机。", 409)
            data["sampling_policy"] = {PIPELINE_VERSION: "one_second", LEGACY_HALF_PIPELINE: "half_second"}.get(data["pipeline_version"], "legacy_uniform")
            record = self.audio_record(video_id)
            data["audio"] = record["audio"]
            data["audio_revision"] = record["revision"]
            data["sound_clues"] = record["sound_clues"]
            data['audio_warnings'] = record['audio_warnings']
            for frame in data["frames"]:
                frame["url"] = f"/api/videos/{video_id}/frames/{frame['index']}"
                frame["detail_url"] = f"/api/videos/{video_id}/frames/{frame['index']}/detail" if (directory / f"detail-{frame['index']}.jpg").is_file() else None
            return VideoInfo(**data, video_id=video_id, video_url=f"/api/videos/{video_id}/file", result=None if self.isolated else self._cached(directory))
        except (KeyError, ValidationError, json.JSONDecodeError) as exc:
            raise VideoError("本机视频记录无法读取，请重新上传。", 500) from exc

    def upload(self, source) -> VideoInfo:
        if not UPLOAD_LOCK.acquire(blocking=False):
            raise VideoError("已有视频正在抽帧，请稍后再上传。", 409)
        try:
            root = self.settings.video_storage_dir.resolve()
            root.mkdir(parents=True, exist_ok=True)
            with upload_workspace(root) as directory:
                if directory.parent != root:
                    raise VideoError("视频存储位置异常。", 500)
                digest = hashlib.sha256((PIPELINE_VERSION + DETAIL_VERSION + AUDIO_VERSION + str(self.settings.audio_enabled) + str(self.settings.audio_model_dir.resolve()) + str(self.settings.video_max_frames)
                    + str(self.settings.video_max_seconds)).encode())
                total = 0
                with (directory / "source.mp4").open("wb") as output:
                    while chunk := source.read(1024 * 1024):
                        total += len(chunk)
                        if total > self.settings.video_max_bytes:
                            raise VideoError("视频超过大小限制，默认最多 50 MB。", 413)
                        digest.update(chunk)
                        output.write(chunk)
                if not total:
                    raise VideoError("视频内容为空。")
                video_id = digest.hexdigest()
                target = root / video_id
                if (target / "manifest.json").is_file():
                    audio = self.info(video_id).audio
                    if audio.status in {"failed", "unavailable"} and self.settings.audio_enabled:
                        self._prepare_audio(target)
                    return self.info(video_id)
                command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("video_extract.py")),
                    str(directory), str(self.settings.video_max_seconds), str(self.settings.video_max_frames)]
                try:
                    process = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=self.settings.video_decode_timeout_seconds,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except subprocess.TimeoutExpired as exc:
                    raise VideoError("视频处理超时，请缩短视频或降低分辨率后上传。", 422) from exc
                if process.returncode:
                    error_path = directory / "extract-error.json"
                    message = json.loads(error_path.read_text(encoding="utf-8"))["detail"] if error_path.is_file() else "视频无法解码，请重新导出。"
                    raise VideoError(message, 422)
                if not (directory / "manifest.json").is_file():
                    raise VideoError("视频抽帧没有完成，请重新上传。", 422)
                manifest_path = directory / "manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["pipeline_version"] = PIPELINE_VERSION
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                self._prepare_audio(directory)
                directory.rename(target)
                return self.info(video_id)
        finally:
            UPLOAD_LOCK.release()

    def analyze(self, video_id: str) -> VideoAnswer:
        directory = video_directory(video_id, self.settings)
        cached = self._cached(directory)
        if cached:
            return cached
        if not ANALYSIS_LOCK.acquire(blocking=False):
            raise VideoError("已有视频正在分析，请等待完成后再试。", 409)
        try:
            cached = self._cached(directory)
            if cached:
                return cached
            if not has_api_key(self.settings):
                raise DeepSeekError("尚未配置 DeepSeek API Key，请配置后重启服务。", 503)
            answer = self._observe(self.info(video_id))
            path = self._cache_path(directory)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, prefix=".analysis-", delete=False) as output:
                    temporary = Path(output.name)
                    output.write(answer.model_dump_json())
                os.replace(temporary, path)
            except OSError as exc:
                # 明确提示可能已计费，防止用户以为没有调用而反复点击。
                raise VideoError("分析已调用模型，但本机结果保存失败；请检查存储权限，重试可能再次产生用量。", 500) from exc
            finally:
                if temporary:
                    temporary.unlink(missing_ok=True)
            return answer
        finally:
            ANALYSIS_LOCK.release()
