"""图片与聊天共用的官方 API 客户端。"""
import base64
import hashlib
import json
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.services.images import find_image
from app.services.source_files import TRUNCATED_CODE_MESSAGE, has_unclosed_code_fence

API_URL = "https://api.deepseek.com/chat/completions"


class DeepSeekError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class CodeOutputTruncated(DeepSeekError):
    def __init__(self, detail: str = TRUNCATED_CODE_MESSAGE) -> None:
        super().__init__(detail, 502)


def check_code_output(answer: str, *, truncated: bool = False) -> None:
    if truncated or has_unclosed_code_fence(answer):
        raise CodeOutputTruncated()


class TokenUsage(BaseModel):
    model_config = ConfigDict(title="模型用量")
    prompt_tokens: int = Field(ge=0, title="输入用量", description="图片、对话和提问的输入 token 数量。")
    completion_tokens: int = Field(ge=0, title="输出用量", description="回复的输出 token 数量。")
    total_tokens: int = Field(ge=0, title="总用量", description="本次 token 总数，不是金额。")


def add_usage(first: TokenUsage | None, second: TokenUsage | None) -> TokenUsage | None:
    if first is None or second is None:
        return first or second
    return TokenUsage(prompt_tokens=first.prompt_tokens + second.prompt_tokens,
                      completion_tokens=first.completion_tokens + second.completion_tokens,
                      total_tokens=first.total_tokens + second.total_tokens)


class ModelReply(BaseModel):
    answer: str
    model: str
    usage: TokenUsage | None = None
    truncated: bool = False


class _Message(BaseModel):
    content: str | None = None


class _Choice(BaseModel):
    message: _Message
    finish_reason: str | None = None


class _Completion(BaseModel):
    choices: list[_Choice] = Field(min_length=1)
    model: str
    usage: TokenUsage | None = None


def has_api_key(settings: Settings) -> bool:
    if settings.offline_demo_manifest and settings.offline_demo_manifest.is_file():
        return True
    return bool(settings.deepseek_api_key.get_secret_value().strip())


def demo_accepts_file(manifest: Path, digest: str, mode: str) -> bool:
    """仅允许清单中的完整文件，禁止用相同的一帧替代整段视频。"""
    try:
        samples = json.loads(manifest.read_text(encoding="utf-8"))["samples"]
        return any(item["mode"] == mode and item["file_sha256"] == digest for item in samples)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _offline_demo_reply(messages: list[dict], manifest_path: Path) -> ModelReply:
    """显式离线演示回放：仅按消息中图片字节内容 SHA-256 精确匹配预存模拟响应，零外部网络请求。"""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DeepSeekError("离线演示清单读取失败，请检查 demo_samples/manifest.json。", 500) from exc

    img_hashes: set[str] = set()
    for msg in messages:
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            url = str((part.get("image_url") or {}).get("url") or "")
            if ";base64," in url:
                raw_b64 = url.split(";base64,", 1)[1]
                try:
                    raw = base64.b64decode(raw_b64, validate=True)
                    img_hashes.add(hashlib.sha256(raw).hexdigest())
                except Exception:
                    raise DeepSeekError("离线演示素材无效。", 422)
            else:
                raise DeepSeekError("离线演示仅支持本地样例。", 422)

    samples = manifest.get("samples") if isinstance(manifest, dict) else None
    if isinstance(samples, list):
        for item in samples:
            if not isinstance(item, dict):
                continue
            known = set(item.get("image_sha256_list") or [])
            if img_hashes and img_hashes <= known:
                answer = str(item.get("simulated_reply") or "").strip()
                if answer:
                    return ModelReply(
                        answer=answer,
                        model="offline-demo-replay",
                        usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                        truncated=False,
                    )

    raise DeepSeekError(
        "当前处于离线演示模式（未连接外网），仅支持 demo_samples/ 中已校验的预置样例。"
        "当前上传文件与预置样例内容哈希不匹配；如需分析其他题目，请在 backend/.env 配置 DEEPSEEK_API_KEY 并使用 VisionSoul.cmd 启动在线模式。",
        422,
    )


def image_part(image_id: str, settings: Settings, *, code_reading: bool = False, high_detail: bool = False) -> dict:
    found = find_image(image_id, settings)
    if found is None:
        message = "图片编号未找到，请从上传结果复制 image_id，或在工作台重新选择图片。"
        if image_id == "0" * 32:
            message = "当前填写的是全零示例编号，请先上传图片并使用实际返回的 image_id。"
        raise DeepSeekError(message, 404)
    path, media_type = found
    try:
        with path.open("rb") as source:
            data = source.read(settings.upload_max_bytes + 1)
    except OSError as exc:
        raise DeepSeekError("图片暂时无法读取，请重新上传。", 500) from exc
    if not data or len(data) > settings.upload_max_bytes:
        raise DeepSeekError("已保存的图片内容异常，请重新上传。", 400)
    detail = "high" if high_detail else settings.deepseek_image_detail
    if code_reading:
        from app.services.images import code_image_bytes
        try:
            prepared = code_image_bytes(data, labels_only=detail == "low")
        except (OSError, ValueError) as exc:
            raise DeepSeekError("题图预处理失败，请重新选择图片。", 422) from exc
        if prepared is not data and len(prepared) <= settings.upload_max_bytes:
            data, media_type = prepared, "image/png"
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {
        "url": f"data:{media_type};base64,{encoded}", "detail": detail,
    }}


class DeepSeekClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport

    def complete(self, messages: list[dict], *, json_mode: bool = False,
                 max_tokens: int | None = None) -> ModelReply:
        if self.settings.offline_demo_manifest:
            return _offline_demo_reply(messages, self.settings.offline_demo_manifest)
        if not has_api_key(self.settings):
            raise DeepSeekError("尚未配置 DeepSeek API Key，请在 backend/.env 中填写后重启服务。", 503)
        key = self.settings.deepseek_api_key.get_secret_value().strip()
        if not key.isascii() or any(c.isspace() for c in key):
            raise DeepSeekError("DeepSeek 密钥格式不正确，请检查后端配置。", 503)
        payload = {"model": self.settings.deepseek_model, "messages": messages,
                   "thinking": {"type": "disabled"}, "max_tokens": max_tokens or self.settings.deepseek_max_tokens, "stream": False}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            timeout = httpx.Timeout(self.settings.deepseek_timeout_seconds, connect=10.0)
            with httpx.Client(timeout=timeout, transport=self.transport, follow_redirects=False) as client:
                response = client.post(API_URL, headers={"Authorization": "Bearer " + key}, json=payload)
        except httpx.TimeoutException as exc:
            raise DeepSeekError("DeepSeek 响应超时，请稍后再试。", 504) from exc
        except httpx.RequestError as exc:
            raise DeepSeekError("暂时无法连接 DeepSeek，请检查网络后重试。", 502) from exc
        if response.status_code in {401, 403}:
            raise DeepSeekError("DeepSeek 密钥认证失败，请检查后端 API Key 配置。", 503)
        if response.status_code == 402:
            raise DeepSeekError("DeepSeek API 余额不足，请检查开放平台账户。", 503)
        if response.status_code == 429:
            raise DeepSeekError("DeepSeek 请求过于频繁，请稍后再试。", 503)
        if not 200 <= response.status_code < 300:
            raise DeepSeekError("DeepSeek 暂时无法完成请求，请稍后再试。", 502)
        try:
            completion = _Completion.model_validate(response.json())
        except ValueError as exc:
            raise DeepSeekError("DeepSeek 返回了无法解析的结果，请稍后再试。", 502) from exc
        choice = completion.choices[0]
        answer = (choice.message.content or "").strip()
        truncated = choice.finish_reason == "length"
        if not answer and not truncated:
            raise DeepSeekError("DeepSeek 没有返回有效回复，请换一个问题重试。", 502)
        return ModelReply(answer=answer, model=completion.model, usage=completion.usage,
                          truncated=truncated)
