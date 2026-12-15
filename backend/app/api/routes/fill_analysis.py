"""Opt-in code blank analysis and media transcription on the local workbench."""
import base64
import logging
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.api.routes.chat import is_local_browser
from app.core.config import Settings, get_settings
from app.services.mistake_memory import collect_mistakes
from app.services.deepseek import DeepSeekClient, DeepSeekError, image_part
from app.services.fill_analysis import Language, MAX_BLANKS, analyze_fill
from app.services.local_ide import open_fill_source
from app.services.python_sandbox import CaseSpec, PythonTest
from app.services.videos import VideoError, VideoService, video_directory

router = APIRouter(prefix="/api/fill-analysis", tags=["填空错题解析"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
Fragment = Annotated[str, Field(max_length=2048)]
ImageID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "fill_template.md").read_text(encoding="utf-8")
ANALYSIS_LOCK = Lock()
logger = logging.getLogger(__name__)


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language
    template: str = Field(min_length=1, max_length=16000)
    answers: dict[int, Fragment] = Field(min_length=1, max_length=MAX_BLANKS)
    references: dict[int, Fragment] = Field(default_factory=dict, max_length=MAX_BLANKS)
    cases: list[CaseSpec] = Field(min_length=1, max_length=3)
    task_note: str = Field(default="", max_length=600)


class TranscribeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language
    image_ids: list[ImageID] = Field(default_factory=list, max_length=5)
    video_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def one_media_source(self):
        if bool(self.image_ids) == bool(self.video_id):
            raise ValueError("请选择图片或一段视频作为题面。")
        return self


class TemplateDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: str = Field(max_length=16000)
    note: str = Field(default="", max_length=300)


def require_local(request: Request):
    if not is_local_browser(request):
        raise HTTPException(403, "请从本机工作台发起填空解析。")


def sampled_video_parts(settings: Settings, video_id: str) -> list[dict]:
    info = VideoService(settings, isolated=True, system_prompt=PROMPT).info(video_id)
    directory = video_directory(video_id, settings)
    count = min(4, len(info.frames))
    selected = [info.frames[round(i * (len(info.frames) - 1) / max(1, count - 1))] for i in range(count)]
    parts = []
    for frame in selected:
        path = directory / f"frame-{frame.index}.jpg"
        detail = directory / f"detail-{frame.index}.jpg"
        if detail.is_file():
            path = detail
        if path.resolve().parent != directory:
            raise VideoError("视频抽帧不可用，请重新上传。", 422)
        with path.open("rb") as handle:
            data = handle.read(3 * 1024 * 1024 + 1)
        if not data or len(data) > 3 * 1024 * 1024:
            raise VideoError("视频抽帧超出转录范围，请改用题目截图。", 422)
        parts.append({"type": "text", "text": f"视频 {frame.time_seconds:.2f} 秒"})
        parts.append({"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii"), "detail": "high"}})
    if not parts:
        raise VideoError("没有可用的采样画面，请改用题目截图。", 422)
    return parts


@router.post("/template", summary="从已上传素材转录空位模板（一次模型调用）")
def transcribe(body: TranscribeRequest, request: Request, settings: SettingsDep) -> dict:
    require_local(request)
    try:
        media = (sampled_video_parts(settings, body.video_id) if body.video_id else
                 [image_part(key, settings) for key in dict.fromkeys(body.image_ids)])
        reply = DeepSeekClient(settings).complete([
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": [{"type": "text", "text": f"请按 {body.language} 转录代码骨架。"}, *media]},
        ], json_mode=True, max_tokens=min(4096, settings.code_max_tokens))
    except (DeepSeekError, VideoError) as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(422, "素材暂时无法读取，请重新上传。") from exc
    try:
        if reply.truncated:
            raise ValueError("truncated template")
        draft = TemplateDraft.model_validate_json(reply.answer)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "题面转录未完整返回，请直接粘贴模板或换一张更清晰的图。") from exc
    return {**draft.model_dump(), "usage": reply.usage}


@router.post("/run", summary="逐空验证用户的原始作答（本机 WASI）")
def analyze(body: AnalysisRequest, request: Request, settings: SettingsDep) -> dict:
    require_local(request)
    if (body.language == "c" and not settings.c_sandbox_enabled
            or body.language == "python" and not settings.python_sandbox_enabled):
        raise HTTPException(503, "所选语言的本机沙箱尚未启用。")
    if not ANALYSIS_LOCK.acquire(blocking=False):
        raise HTTPException(409, "已有填空作答在验证，请等待完成。")
    try:
        analysis = analyze_fill(settings, body.language, body.template, body.answers, body.references,
                                PythonTest(cases=body.cases), body.task_note)
        from app.services.mistake_stats import apply_history
        apply_history(settings, analysis.review.view)
        try:
            desktop = open_fill_source(settings, body.language, analysis.source, analysis.original,
                                       origin=f"{request.url.scheme}://{request.url.netloc}",
                                       outline=analysis.outline, review=analysis.review)
        except (OSError, ValueError):
            logger.warning("填空解析的桌面交付失败", exc_info=True)
            desktop = {"opened": False}
        collect_mistakes(settings, analysis.review.view, body.template, task_note=body.task_note)
        return {**analysis.report, "desktop": desktop, "wrong_explanation": analysis.review,
                "review_view": analysis.review.view}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "本机试跑目录暂时不可用，请检查权限。") from exc
    finally:
        ANALYSIS_LOCK.release()
