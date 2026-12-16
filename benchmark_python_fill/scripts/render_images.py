"""将 benchmark_python_fill/ground_truth/problems.json 渲染为模拟真实 Python IDE/网页代码块截图。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "benchmark_python_fill"
GT_PATH = BASE_DIR / "ground_truth" / "problems.json"
IMG_DIR = BASE_DIR / "images"
IMG_DIR.mkdir(parents=True, exist_ok=True)

PY_KEYWORDS = {
    "def", "return", "if", "elif", "else", "for", "while", "in",
    "break", "continue", "and", "or", "not", "True", "False", "None",
}
PY_BUILTINS = {
    "int", "input", "print", "range", "len", "list", "map", "str", "float",
}

TOKEN_RE = re.compile(
    r'(#[^\n]*)'                                  # comment
    r'|(f?"(?:\\.|[^"\\])*"|f?\'(?:\\.|[^\'\\])*\')'  # string
    r'|(\b\d+(?:\.\d+)?\b)'                       # number
    r'|(\b[A-Za-z_][A-Za-z0-9_]*\b)'              # identifier
)

LIGHT_THEME = {
    "bg": (255, 255, 255),
    "header_bg": (244, 246, 249),
    "header_fg": (90, 98, 110),
    "border": (222, 226, 232),
    "prompt_bg": (248, 250, 252),
    "prompt_fg": (35, 42, 52),
    "text": (36, 41, 47),
    "keyword": (175, 42, 130),
    "builtin": (0, 92, 197),
    "string": (34, 134, 58),
    "number": (0, 92, 197),
    "comment": (110, 119, 129),
    "faint_comment": (168, 176, 186),
    "line_no": (170, 178, 188),
}

DARK_THEME = {
    "bg": (24, 26, 31),
    "header_bg": (34, 37, 44),
    "header_fg": (158, 166, 178),
    "border": (52, 56, 66),
    "prompt_bg": (30, 33, 40),
    "prompt_fg": (222, 226, 232),
    "text": (218, 222, 230),
    "keyword": (198, 120, 221),
    "builtin": (97, 175, 239),
    "string": (152, 195, 121),
    "number": (209, 154, 102),
    "comment": (150, 160, 175),
    "faint_comment": (178, 186, 198),
    "line_no": (92, 99, 112),
}


def load_font(size: int, mono: bool = True) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simsun.ttc",
            "C:/Windows/Fonts/consola.ttf",
        ]
        if not mono
        else [
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/consola.ttf",
        ]
    )
    # 混合中英文（含 ①②③④⑤）统一优先使用微软雅黑或等宽中英字体，避免圈号乱码
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def load_code_fonts(size: int):
    ascii_font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", size) if Path("C:/Windows/Fonts/consola.ttf").exists() else load_font(size)
    cjk_font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size) if Path("C:/Windows/Fonts/msyh.ttc").exists() else ascii_font
    return ascii_font, cjk_font


def is_ascii_char(ch: str) -> bool:
    return ord(ch) < 128


def draw_mixed_text(draw: ImageDraw.ImageDraw, x: float, y: float, text: str, color: tuple, ascii_font, cjk_font) -> float:
    cur_x = x
    buf = []
    buf_ascii = None

    def flush():
        nonlocal cur_x
        if not buf:
            return
        seg = "".join(buf)
        font = ascii_font if buf_ascii else cjk_font
        draw.text((cur_x, y), seg, fill=color, font=font)
        cur_x += draw.textlength(seg, font=font)
        buf.clear()

    for ch in text:
        a = is_ascii_char(ch)
        if buf_ascii is None:
            buf_ascii = a
            buf.append(ch)
        elif a == buf_ascii:
            buf.append(ch)
        else:
            flush()
            buf_ascii = a
            buf.append(ch)
    flush()
    return cur_x


def tokenize_py_line(line: str, theme: dict, faint_comment: bool = False) -> list[tuple[str, tuple]]:
    parts: list[tuple[str, tuple]] = []
    pos = 0
    for m in TOKEN_RE.finditer(line):
        if m.start() > pos:
            parts.append((line[pos:m.start()], theme["text"]))
        tok = m.group(0)
        if m.group(1):
            col = theme["faint_comment"] if faint_comment else theme["comment"]
            parts.append((tok, col))
        elif m.group(2):
            parts.append((tok, theme["string"]))
        elif m.group(3):
            parts.append((tok, theme["number"]))
        elif m.group(4):
            if tok in PY_KEYWORDS:
                parts.append((tok, theme["keyword"]))
            elif tok in PY_BUILTINS:
                parts.append((tok, theme["builtin"]))
            else:
                parts.append((tok, theme["text"]))
        pos = m.end()
    if pos < len(line):
        parts.append((line[pos:], theme["text"]))
    return parts


def wrap_lines(text: str, max_chars: int = 44) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines():
        if not raw:
            out.append("")
            continue
        cur = ""
        for ch in raw:
            cur += ch
            if len(cur) >= max_chars:
                out.append(cur)
                cur = ""
        if cur:
            out.append(cur)
    return out


def render_code_card(
    out_path: Path,
    *,
    title: str,
    prompt_text: str | None,
    code_lines: list[str] | None,
    start_line_no: int = 1,
    dark: bool = False,
    font_size: int = 21,
    faint_comment: bool = False,
    part_label: str = "",
) -> tuple[int, int]:
    theme = DARK_THEME if dark else LIGHT_THEME
    ascii_font, cjk_font = load_code_fonts(font_size)
    prompt_font = load_font(max(16, font_size - 2), mono=False)
    header_font = load_font(max(14, font_size - 4), mono=False)

    pad_x = 34
    header_h = 44
    line_h = int(font_size * 1.62)
    prompt_line_h = int(max(16, font_size - 2) * 1.55)

    prompt_wrapped = wrap_lines(prompt_text, max_chars=46 if font_size >= 19 else 56) if prompt_text else []
    prompt_box_h = (len(prompt_wrapped) * prompt_line_h + 28) if prompt_wrapped else 0

    # 计算所需宽度
    tmp_img = Image.new("RGB", (10, 10))
    tmp_draw = ImageDraw.Draw(tmp_img)
    max_w = 820 if font_size >= 19 else 760
    if code_lines:
        for ln in code_lines:
            w = sum(tmp_draw.textlength(ch, font=(ascii_font if is_ascii_char(ch) else cjk_font)) for ch in ln)
            max_w = max(max_w, int(w) + pad_x * 2 + 80)
    width = min(max_w, 1280)

    code_h = (len(code_lines) * line_h + 36) if code_lines else 0
    height = header_h + (prompt_box_h + 16 if prompt_box_h else 0) + code_h + 32

    img = Image.new("RGB", (width, height), theme["bg"])
    draw = ImageDraw.Draw(img)

    # 顶栏
    draw.rectangle([0, 0, width, header_h], fill=theme["header_bg"])
    draw.line([0, header_h, width, header_h], fill=theme["border"], width=1)
    header_text = f"python   {title}" + (f"  ({part_label})" if part_label else "")
    draw.text((22, 11), header_text, fill=theme["header_fg"], font=header_font)
    draw.text((width - 110, 11), "复制   下载", fill=theme["header_fg"], font=header_font)

    y = header_h + 14
    if prompt_wrapped:
        draw.rounded_rectangle(
            [20, y, width - 20, y + prompt_box_h],
            radius=8,
            fill=theme["prompt_bg"],
            outline=theme["border"],
            width=1,
        )
        py = y + 14
        for pl in prompt_wrapped:
            draw.text((36, py), pl, fill=theme["prompt_fg"], font=prompt_font)
            py += prompt_line_h
        y += prompt_box_h + 16

    if code_lines:
        cy = y + 10
        for idx, line in enumerate(code_lines):
            ln_no = str(start_line_no + idx).rjust(2)
            draw.text((22, cy), ln_no, fill=theme["line_no"], font=ascii_font)
            x = 72.0
            for seg, col in tokenize_py_line(line, theme, faint_comment=faint_comment):
                x = draw_mixed_text(draw, x, cy, seg, col, ascii_font, cjk_font)
            cy += line_h

    img.save(out_path, format="PNG")
    return img.size


def main() -> None:
    problems = json.loads(GT_PATH.read_text(encoding="utf-8"))
    for p in problems:
        pid = p["id"]
        style = p["style"]
        dark = style.startswith("dark")
        faint = (style == "light_small_faint") or dark
        font_size = 15 if style == "light_small_faint" else 21
        files = p["image_files"]

        if p["problem_type"] == "complete":
            out = IMG_DIR / files[0]
            sz = render_code_card(
                out,
                title=f"Python 编程题：{p['title']}",
                prompt_text=p["prompt_text"],
                code_lines=None,
                dark=dark,
                font_size=22,
            )
            print(f"{pid} -> {files[0]} {sz}")
        elif len(files) == 1:
            out = IMG_DIR / files[0]
            code_lines = p["student_code"].splitlines()
            sz = render_code_card(
                out,
                title=f"Python 填空题：{p['title']}",
                prompt_text=p["prompt_text"],
                code_lines=code_lines,
                dark=dark,
                font_size=font_size,
                faint_comment=faint,
            )
            print(f"{pid} -> {files[0]} {sz}")
        else:
            code_lines = p["student_code"].splitlines()
            mid = len(code_lines) // 2
            sz1 = render_code_card(
                IMG_DIR / files[0],
                title=f"Python 填空题：{p['title']}",
                prompt_text=p["prompt_text"],
                code_lines=code_lines[:mid],
                start_line_no=1,
                dark=dark,
                font_size=font_size,
                faint_comment=faint,
                part_label="图1/2",
            )
            sz2 = render_code_card(
                IMG_DIR / files[1],
                title=f"Python 填空题：{p['title']}",
                prompt_text=None,
                code_lines=code_lines[mid:],
                start_line_no=mid + 1,
                dark=dark,
                font_size=font_size,
                faint_comment=faint,
                part_label="图2/2",
            )
            print(f"{pid} -> {files[0]} {sz1}, {files[1]} {sz2}")


if __name__ == "__main__":
    main()
