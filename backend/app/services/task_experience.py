"""Retrieve curated programming reminders using only local task text and input labels."""
from collections.abc import Iterable, Sequence
from functools import lru_cache
import json
import logging
from pathlib import Path
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, ValidationError

CATALOG = Path(__file__).resolve().parents[1] / "data" / "task_experiences.json"
logger = logging.getLogger(__name__)
InputMode = Literal["text", "image", "video", "authorized_file"]


class ExperienceHit(BaseModel):
    id: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,39}$")
    category: str = Field(min_length=1, max_length=28)


class Experience(ExperienceHit):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    keywords: tuple[str, ...] = Field(min_length=1, max_length=16)
    pitfall: str = Field(min_length=1, max_length=100)
    reminder: str = Field(min_length=1, max_length=100)
    modes: tuple[InputMode, ...] = ()
    mode_fallback: bool = False
    edit_only: bool = False
    sources: tuple[str, ...] = ()


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


@lru_cache(maxsize=4)
def load_experiences(path: Path = CATALOG) -> tuple[Experience, ...]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("本地编程经验目录无法读取")
        return ()
    if not isinstance(rows, list):
        logger.warning("本地编程经验目录应为 JSON 数组")
        return ()
    entries = {}
    for row in rows:
        try:
            entry = Experience.model_validate(row)
        except ValidationError:
            logger.warning("跳过一条格式无效的本地编程经验")
            continue
        if entry.id in entries:
            logger.warning("跳过重复的本地编程经验编号")
            continue
        entries[entry.id] = entry
    return tuple(entries.values())


def retrieve_experiences(
    task: str, *, modes: Iterable[InputMode] = ("text",), editing: bool = False,
    context: str = "", limit: int = 2, catalog: Sequence[Experience] | None = None,
) -> tuple[Experience, ...]:
    """Rank new instructions above earlier context. Media labels can supply one fallback."""
    current, earlier = _normalize(task[:3000]), _normalize(context[:4000])
    active_modes = set(modes)
    matches = []
    fallback = []
    for entry in load_experiences() if catalog is None else catalog:
        if entry.edit_only and not editing:
            continue
        keywords = {_normalize(word) for word in entry.keywords} - {""}
        current_count = sum(word in current for word in keywords)
        earlier_count = sum(word in earlier for word in keywords)
        mode_match = bool(active_modes.intersection(entry.modes))
        if current_count or earlier_count:
            matches.append((bool(current_count), 4 * current_count + 2 * earlier_count + mode_match, entry))
        elif entry.mode_fallback and mode_match:
            fallback.append(entry)
    matches.sort(key=lambda item: (-item[0], -item[1], item[2].id))
    ranked = [entry for _, _, entry in matches] or sorted(fallback, key=lambda entry: entry.id)[:1]
    return tuple(ranked[:max(0, min(limit, 3))])


def experience_prompt(entries: Sequence[Experience]) -> str:
    if not entries:
        return ""
    reminders = "\n".join(f"- {entry.category}：{' '.join(entry.reminder.split())}" for entry in entries)
    return "\n【历史避坑提醒】以下仅为可选核对项。以当前题面和最新用户更正为准，仅采用适用项。\n" + reminders
