"""Validate the shape of file-based regression samples before local code delivery."""
import csv
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.source_files import FENCE_BLOCK
from app.services.task_requirements import mixed_delimiters

ROW_CHECK_MARKER = re.compile(r"^[ \t]*\[逐行验收\][ \t]*$", re.MULTILINE)
BAD_ROW_TASK = re.compile(r"跳过.{0,10}(?:坏行|脏数据|坏数据|坏记录|非法|无效|错误行)|(?:坏行|脏数据|坏数据|坏记录|非法行|非法记录|无效记录).{0,16}(?:跳过|继续|警告|计数)")
DELIMITER_SYMBOLS = {"逗号": ",", "空白": "space", "制表符": "\t", "分号": ";", "竖线": "|", "换行": "line"}
STOP_ON_BAD_ROW = re.compile(r"(?:禁止|不得|不能|不要|不允许)\s*跳过")


def requests_row_check(reply: str, task: str = "") -> bool:
    if STOP_ON_BAD_ROW.search(task):
        return False
    return bool(ROW_CHECK_MARKER.search(FENCE_BLOCK.sub("", reply.replace("\r\n", "\n"))) or BAD_ROW_TASK.search(task))


class FileRowCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    delimiter: Literal[",", "\t", ";", "|", "space", "line"]
    field_count: int = Field(ge=1, le=32, strict=True)
    header: Literal["none", "count", "columns"]
    bad_row: int | None = Field(default=None, ge=2, le=40, strict=True)
    warning: str = Field(default="", min_length=1, max_length=140)
    after_bad: str = Field(default="", min_length=1, max_length=140)

    def valid_row(self, row: str) -> bool:
        if not row.strip():
            return False
        if self.delimiter == "line":
            return self.field_count == 1
        if self.delimiter == "space":
            return len(row.split()) == self.field_count
        try:
            fields = next(csv.reader([row], delimiter=self.delimiter, strict=True))
        except csv.Error:
            return False
        return len(fields) == self.field_count

    def record_lines(self, content: str) -> list[str] | None:
        lines = content.lstrip("\ufeff").splitlines()
        if self.header == "none":
            return lines
        if not lines:
            return None
        if self.header == "count":
            count = lines[0].strip()
            if not count.isascii() or not count.isdecimal() or (count.lstrip("0") or "0") != str(len(lines) - 1):
                return None
        elif not self.valid_row(lines[0]):
            return None
        return lines[1:]

    def sample_problem(self, content: str, expected: str | None) -> str | None:
        rows = self.record_lines(content)
        if expected is None:
            return "文件自测缺少屏幕预期输出 expected。"
        if self.bad_row is None:
            if not rows or not all(self.valid_row(row) for row in rows):
                return "文件自测的合法记录与声明列数或分隔符不一致。"
            return None
        if rows is None or self.bad_row >= len(rows):
            return "文件自测需有合法表头，以及合法行、坏行、后续合法行。"
        valid = [self.valid_row(row) for row in rows]
        if valid != [index != self.bad_row for index in range(1, len(rows) + 1)]:
            return "文件自测的分隔符或字段数不一致，需只放一条缺列坏行，并在其后保留合法记录。"
        warning, after_bad = self.warning.strip(), self.after_bad.strip()
        expected_lines = expected.splitlines()
        if not warning or not after_bad or after_bad == warning or warning not in expected_lines or after_bad not in expected_lines:
            return "文件自测的预期输出需同时核对坏行警告和后续合法行产生的结果。"
        return None

    def contract_problem(self, checklist: dict) -> str | None:
        declared = checklist.get("字段分隔符", "")
        levels = mixed_delimiters(declared)
        symbol = DELIMITER_SYMBOLS.get(levels[0] if levels else declared)
        if symbol and self.delimiter != symbol:
            return f"逐行样例的分隔符与题意清单不一致，应使用「{declared}」。"
        structure = checklist.get("输入样例结构", "")
        if re.search(r"无表头|没有表头|不含表头", structure):
            expected_header = "none"
        elif re.search(r"(?:首行|第一行)(?:为|是|写)?(?:数据)?(?:行数|记录数|总行数)", structure):
            expected_header = "count"
        elif re.search(r"表头\s*[:：]?\s*[A-Za-z_]\w*[,|;]|(?:有|含|跳过|保留)表头", structure):
            expected_header = "columns"
        else:
            expected_header = None
        if expected_header and self.header != expected_header:
            return "文件自测的表头和题意清单不符，请按最新输入结构重新生成。"
        count = re.search(r"(?<!第)(?<!\d)([1-9][0-9]?|[一二三四五六七八九十])\s*列", structure)
        if count:
            value = count[1]
            size = int(value) if value.isascii() else "一二三四五六七八九十".index(value) + 1
            if size != self.field_count:
                return f"逐行样例需要 {size} 列，与清单不一致。"
        return None

    def file_problem(self, content: str) -> str | None:
        rows = self.record_lines(content)
        if rows is None:
            return "所选文件的表头与本题的输入格式不一致。"
        if any(row.strip() for row in rows) and not any(self.valid_row(row) for row in rows):
            delimiter = {"space": "空白", "\t": "制表符"}.get(self.delimiter, repr(self.delimiter))
            return f"所选文件没有符合本题输入约定的数据行。当前程序预期以{delimiter}分隔的 {self.field_count} 列；请核对原题或数据文件。"
        return None
