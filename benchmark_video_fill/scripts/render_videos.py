"""使用 Pillow + PyAV (H.264) 生成 20 段模拟真实 IDE 录屏/拍摄视频，保存代表帧与 SHA-256 清单。"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "benchmark_video_fill"
GT_PATH = BASE_DIR / "ground_truth" / "problems.json"
VID_DIR = BASE_DIR / "videos"
FRM_DIR = BASE_DIR / "frames"
VID_DIR.mkdir(parents=True, exist_ok=True)
FRM_DIR.mkdir(parents=True, exist_ok=True)

W, H = 1280, 720
FPS = 10

VIDEO_SPECS = [
    {"vid": "C01_A", "pid": "C01", "group": "A", "duration": 8,  "dark": False, "mode": "static",       "font_size": 21, "desc": "浅色IDE静态展示(8s)"},
    {"vid": "C01_B", "pid": "C01", "group": "B", "duration": 16, "dark": False, "mode": "slow_scroll",  "font_size": 26, "desc": "浅色IDE缓慢滚动(16s)"},
    {"vid": "C02_A", "pid": "C02", "group": "A", "duration": 10, "dark": True,  "mode": "static",       "font_size": 20, "desc": "黑色IDE静态展示(10s)"},
    {"vid": "C02_B", "pid": "C02", "group": "B", "duration": 15, "dark": True,  "mode": "fast_scroll",  "font_size": 26, "desc": "黑色IDE快速滚动(15s)"},
    {"vid": "C03_A", "pid": "C03", "group": "A", "duration": 12, "dark": False, "mode": "split_two",    "font_size": 26, "desc": "浅色代码上下分屏展示(12s)"},
    {"vid": "C03_B", "pid": "C03", "group": "B", "duration": 18, "dark": False, "mode": "phone_cam",    "font_size": 24, "desc": "模拟手机拍摄轻微倾斜抖动(18s)"},
    {"vid": "C04_A", "pid": "C04", "group": "A", "duration": 16, "dark": True,  "mode": "slow_scroll",  "font_size": 26, "desc": "黑色IDE缓慢滚动(16s)"},
    {"vid": "C04_B", "pid": "C04", "group": "B", "duration": 20, "dark": True,  "mode": "scroll_back",  "font_size": 26, "desc": "先向下滚动再向上回看(20s)"},
    {"vid": "C05_A", "pid": "C05", "group": "A", "duration": 8,  "dark": False, "mode": "static",       "font_size": 20, "desc": "普通静态代码录屏(8s)"},
    {"vid": "C05_B", "pid": "C05", "group": "B", "duration": 15, "dark": False, "mode": "small_scroll", "font_size": 17, "desc": "小字号长代码滚动(15s)"},
    {"vid": "PY01_A", "pid": "PY01", "group": "A", "duration": 8,  "dark": False, "mode": "static",       "font_size": 22, "desc": "浅色IDE静态展示(8s)"},
    {"vid": "PY01_B", "pid": "PY01", "group": "B", "duration": 16, "dark": False, "mode": "slow_scroll",  "font_size": 28, "desc": "浅色IDE缓慢滚动(16s)"},
    {"vid": "PY02_A", "pid": "PY02", "group": "A", "duration": 10, "dark": True,  "mode": "static",       "font_size": 22, "desc": "黑色IDE静态展示(10s)"},
    {"vid": "PY02_B", "pid": "PY02", "group": "B", "duration": 15, "dark": True,  "mode": "fast_scroll",  "font_size": 28, "desc": "黑色IDE快速滚动(15s)"},
    {"vid": "PY03_A", "pid": "PY03", "group": "A", "duration": 12, "dark": True,  "mode": "split_two",    "font_size": 27, "desc": "黑色IDE上下分段展示(12s)"},
    {"vid": "PY03_B", "pid": "PY03", "group": "B", "duration": 18, "dark": True,  "mode": "phone_cam",    "font_size": 25, "desc": "模拟手机拍摄及轻微抖动(18s)"},
    {"vid": "PY04_A", "pid": "PY04", "group": "A", "duration": 16, "dark": False, "mode": "slow_scroll",  "font_size": 28, "desc": "长代码缓慢滚动(16s)"},
    {"vid": "PY04_B", "pid": "PY04", "group": "B", "duration": 20, "dark": False, "mode": "fast_pause",   "font_size": 28, "desc": "快速滚动并局部停留(20s)"},
    {"vid": "PY05_A", "pid": "PY05", "group": "A", "duration": 8,  "dark": False, "mode": "static",       "font_size": 22, "desc": "浅色IDE静态展示(8s)"},
    {"vid": "PY05_B", "pid": "PY05", "group": "B", "duration": 15, "dark": True,  "mode": "small_scroll", "font_size": 17, "desc": "小字号黑底代码滚动(15s)"},
]

C_KW = {"int", "char", "float", "double", "void", "for", "while", "if", "else", "return", "include"}
PY_KW = {"def", "return", "if", "elif", "else", "for", "while", "in", "break", "continue", "and", "or", "not", "True", "False", "None"}
PY_BI = {"int", "input", "print", "range", "len", "list", "map", "str", "float"}
C_BI = {"printf", "scanf", "main"}

C_TOK_RE = re.compile(r'(//[^\n]*)|("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)')
PY_TOK_RE = re.compile(r'(#[^\n]*)|(f?"(?:\\.|[^"\\])*"|f?\'(?:\\.|[^\'\\])*\')|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)')

LIGHT = {
    "bg": (255, 255, 255), "header_bg": (243, 245, 248), "header_fg": (88, 96, 108),
    "border": (220, 224, 230), "prompt_bg": (247, 249, 252), "prompt_fg": (32, 38, 48),
    "text": (34, 39, 46), "kw": (175, 42, 130), "bi": (0, 92, 197),
    "str": (34, 134, 58), "num": (0, 92, 197), "cmt": (118, 126, 136), "ln": (165, 173, 184),
}
DARK = {
    "bg": (24, 26, 31), "header_bg": (34, 37, 44), "header_fg": (162, 170, 182),
    "border": (54, 58, 68), "prompt_bg": (30, 33, 40), "prompt_fg": (224, 228, 234),
    "text": (220, 224, 232), "kw": (198, 120, 221), "bi": (97, 175, 239),
    "str": (152, 195, 121), "num": (209, 154, 102), "cmt": (158, 168, 182), "ln": (94, 102, 116),
}


def load_fonts(size: int):
    ascii_f = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", size)
    cjk_f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)
    prompt_f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", max(16, size - 2))
    header_f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    return ascii_f, cjk_f, prompt_f, header_f


def draw_mixed(draw: ImageDraw.ImageDraw, x: float, y: float, text: str, color: tuple, af, cf) -> float:
    cur_x = x
    buf = []
    buf_ascii = None

    def flush():
        nonlocal cur_x
        if not buf:
            return
        seg = "".join(buf)
        font = af if buf_ascii else cf
        draw.text((cur_x, y), seg, fill=color, font=font)
        cur_x += draw.textlength(seg, font=font)
        buf.clear()

    for ch in text:
        a = ord(ch) < 128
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


def tokenize_line(line: str, lang: str, theme: dict) -> list[tuple[str, tuple]]:
    pat = C_TOK_RE if lang == "c" else PY_TOK_RE
    kws = C_KW if lang == "c" else PY_KW
    bis = C_BI if lang == "c" else PY_BI
    out = []
    pos = 0
    for m in pat.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], theme["text"]))
        tok = m.group(0)
        if m.group(1):
            out.append((tok, theme["cmt"]))
        elif m.group(2):
            out.append((tok, theme["str"]))
        elif m.group(3):
            out.append((tok, theme["num"]))
        elif m.group(4):
            if tok in kws:
                out.append((tok, theme["kw"]))
            elif tok in bis:
                out.append((tok, theme["bi"]))
            else:
                out.append((tok, theme["text"]))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], theme["text"]))
    return out


def wrap_text(text: str, max_chars: int = 56) -> list[str]:
    out = []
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


def render_document_canvas(problem: dict, *, dark: bool, font_size: int, extra_padding_lines: bool = False) -> Image.Image:
    """将完整题意 + 完整学生作答代码渲染为一张长画布（宽度固定 1280，高度自适应，供视口裁切与滚动）。"""
    theme = DARK if dark else LIGHT
    af, cf, pf, _ = load_fonts(font_size)
    lang = problem["language"]

    prompt_lines = wrap_text(problem["prompt_text"], max_chars=56 if font_size <= 22 else 46)
    code_lines = problem["student_code"].splitlines()
    if extra_padding_lines:
        # 模拟小字号长代码文档上下文（仅空行与文件头说明，不泄露答案）
        prefix = [
            f"{'//' if lang == 'c' else '#'} 实验练习：{problem['title']}",
            f"{'//' if lang == 'c' else '#'} 请核对以下程序中的 5 处填空实现",
            "",
        ]
        suffix = ["", f"{'//' if lang == 'c' else '#'} 程序结束"]
        code_lines = prefix + code_lines + suffix

    line_h = int(font_size * 1.56)
    p_line_h = int(max(16, font_size - 2) * 1.5)
    p_box_h = len(prompt_lines) * p_line_h + 26
    code_h = len(code_lines) * line_h + 44
    total_h = max(H - 46, p_box_h + 24 + code_h + 40)

    canvas = Image.new("RGB", (W, total_h), theme["bg"])
    draw = ImageDraw.Draw(canvas)

    # 题意框
    y = 14
    draw.rounded_rectangle([24, y, W - 24, y + p_box_h], radius=8, fill=theme["prompt_bg"], outline=theme["border"], width=1)
    py = y + 12
    for pl in prompt_lines:
        draw.text((40, py), pl, fill=theme["prompt_fg"], font=pf)
        py += p_line_h
    y += p_box_h + 18

    # 代码区
    for idx, line in enumerate(code_lines, 1):
        draw.text((28, y), str(idx).rjust(2), fill=theme["ln"], font=af)
        x = 84.0
        for seg, col in tokenize_line(line, lang, theme):
            x = draw_mixed(draw, x, y, seg, col, af, cf)
        y += line_h

    return canvas


def compose_frame(canvas: Image.Image, scroll_y: int, problem: dict, *, dark: bool, frame_idx: int, mode: str, t_sec: float) -> Image.Image:
    theme = DARK if dark else LIGHT
    _, _, _, hf = load_fonts(20)
    header_h = 46
    view_h = H - header_h
    max_scroll = max(0, canvas.height - view_h)
    sy = max(0, min(int(scroll_y), max_scroll))

    frame = Image.new("RGB", (W, H), theme["bg"])
    draw = ImageDraw.Draw(frame)

    # IDE 顶栏
    draw.rectangle([0, 0, W, header_h], fill=theme["header_bg"])
    draw.line([0, header_h, W, header_h], fill=theme["border"], width=1)
    lang_label = "C (main.c)" if problem["language"] == "c" else "Python (main.py)"
    draw.text((24, 11), f"{lang_label}   —   {problem['title']}", fill=theme["header_fg"], font=hf)
    # 右侧滚动条示意
    crop = canvas.crop((0, sy, W, min(canvas.height, sy + view_h)))
    frame.paste(crop, (0, header_h))

    if max_scroll > 0:
        bar_h = max(36, int(view_h * (view_h / canvas.height)))
        bar_y = header_h + int((view_h - bar_h) * (sy / max_scroll))
        draw.rounded_rectangle([W - 14, bar_y, W - 5, bar_y + bar_h], radius=4, fill=theme["border"])

    # 轻微光标呼吸，模拟真实 IDE 录屏
    if (frame_idx // 5) % 2 == 0:
        draw.rectangle([W - 36, 16, W - 32, 30], fill=theme["kw"])

    if mode == "phone_cam":
        # 模拟手持手机拍摄屏幕：轻微旋转 ±1.1°、平滑抖动 ±5px、轻度柔化
        bg_desk = Image.new("RGB", (W, H), (36, 38, 42) if not dark else (14, 15, 18))
        small = frame.resize((int(W * 0.94), int(H * 0.94)), Image.Resampling.BILINEAR)
        angle = 0.8 + 0.35 * math.sin(t_sec * 1.1)
        rot = small.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(28, 30, 34))
        dx = int(5 * math.sin(t_sec * 1.7))
        dy = int(4 * math.cos(t_sec * 1.3))
        bg_desk.paste(rot, ((W - rot.width) // 2 + dx, (H - rot.height) // 2 + dy))
        frame = bg_desk.filter(ImageFilter.GaussianBlur(radius=0.35))

    return frame


def compute_scroll_y(mode: str, t: float, dur: float, max_scroll: int) -> int:
    if max_scroll <= 0 or mode == "static":
        return 0
    if mode == "split_two":
        return 0 if t < dur * 0.5 else max_scroll
    if mode == "slow_scroll":
        if t < 2.0:
            return 0
        if t > dur - 2.0:
            return max_scroll
        return int(max_scroll * (t - 2.0) / (dur - 4.0))
    if mode == "fast_scroll":
        # 0-2s 顶，2-5s 快滚到底，5-10s 停留底，10-12s 快滚回顶，12-15s 停留顶
        if t < 2.0:
            return 0
        if t < 5.0:
            return int(max_scroll * (t - 2.0) / 3.0)
        if t < 10.0:
            return max_scroll
        if t < 12.0:
            return int(max_scroll * (1.0 - (t - 10.0) / 2.0))
        return 0
    if mode == "scroll_back":
        # 0-2s 顶 -> 2-9s 下滚 -> 9-11s 底 -> 11-18s 回顶 -> 18-20s 顶
        if t < 2.0:
            return 0
        if t < 9.0:
            return int(max_scroll * (t - 2.0) / 7.0)
        if t < 11.0:
            return max_scroll
        if t < 18.0:
            return int(max_scroll * (1.0 - (t - 11.0) / 7.0))
        return 0
    if mode == "fast_pause":
        # 0-2s 顶 -> 2-4s 快滚到中 -> 4-10s 中部停留 -> 10-12s 快滚到底 -> 12-18s 底部停留 -> 18-20s 轻回滚
        mid = int(max_scroll * 0.5)
        if t < 2.0:
            return 0
        if t < 4.0:
            return int(mid * (t - 2.0) / 2.0)
        if t < 10.0:
            return mid
        if t < 12.0:
            return mid + int((max_scroll - mid) * (t - 10.0) / 2.0)
        if t < 18.0:
            return max_scroll
        return int(max_scroll * (1.0 - 0.15 * (t - 18.0) / 2.0))
    if mode in {"small_scroll", "phone_cam"}:
        if t < 2.0:
            return 0
        if t > dur - 2.5:
            return max_scroll
        return int(max_scroll * (t - 2.0) / (dur - 4.5))
    return 0


def render_one(spec: dict, problem: dict) -> dict:
    vid = spec["vid"]
    out_mp4 = VID_DIR / f"{vid}.mp4"
    mode = spec["mode"]
    dur = spec["duration"]
    dark = spec["dark"]
    font_size = spec["font_size"]

    # 静态图自动微调字号确保 100% 一屏完整可见；滚动/分屏类确保高度 > 视口
    if mode == "static":
        canvas = render_document_canvas(problem, dark=dark, font_size=font_size, extra_padding_lines=False)
        while canvas.height > H - 46 and font_size > 15:
            font_size -= 1
            canvas = render_document_canvas(problem, dark=dark, font_size=font_size, extra_padding_lines=False)
    else:
        extra = mode in {"small_scroll", "slow_scroll", "fast_scroll", "scroll_back", "fast_pause", "phone_cam"}
        canvas = render_document_canvas(problem, dark=dark, font_size=font_size, extra_padding_lines=extra)
        if canvas.height <= H - 46 + 80:
            # 适当加高底部留白或字号使滚动真实发生
            padded = Image.new("RGB", (W, H - 46 + 220), DARK["bg"] if dark else LIGHT["bg"])
            padded.paste(canvas, (0, 0))
            canvas = padded

    max_scroll = max(0, canvas.height - (H - 46))
    total_frames = dur * FPS

    container = av.open(str(out_mp4), mode="w")
    stream = container.add_stream("libx264", rate=FPS)
    stream.width = W
    stream.height = H
    stream.pix_fmt = "yuv420p"
    stream.options = {"crf": "20", "preset": "veryfast"}

    rep_times = [1.0, dur * 0.5, dur - 1.5]
    rep_indices = {max(0, min(total_frames - 1, int(rt * FPS))) for rt in rep_times}
    saved_frames = []

    for i in range(total_frames):
        t = i / FPS
        sy = compute_scroll_y(mode, t, float(dur), max_scroll)
        img = compose_frame(canvas, sy, problem, dark=dark, frame_idx=i, mode=mode, t_sec=t)
        if i in rep_indices:
            fp = FRM_DIR / f"{vid}_t{int(round(t)):02d}s.png"
            img.save(fp)
            saved_frames.append(fp.name)
        av_frame = av.VideoFrame.from_image(img)
        for pkt in stream.encode(av_frame):
            container.mux(pkt)

    for pkt in stream.encode():
        container.mux(pkt)
    container.close()

    # 解码核验
    check = av.open(str(out_mp4))
    vstream = check.streams.video[0]
    codec_name = vstream.codec_context.name
    actual_dur = float(check.duration / av.time_base) if check.duration else float(dur)
    decoded_count = sum(1 for _ in check.decode(video=0))
    check.close()
    assert codec_name == "h264", f"{vid} codec={codec_name}"
    assert decoded_count >= total_frames - 1, f"{vid} decoded={decoded_count}/{total_frames}"

    sha256 = hashlib.sha256(out_mp4.read_bytes()).hexdigest()
    rec = {
        **spec,
        "language": problem["language"],
        "title": problem["title"],
        "mp4_file": out_mp4.name,
        "resolution": f"{W}x{H}",
        "codec": codec_name,
        "actual_duration_sec": round(actual_dur, 2),
        "size_bytes": out_mp4.stat().st_size,
        "sha256": sha256,
        "max_scroll_px": max_scroll,
        "rep_frames": sorted(saved_frames),
    }
    print(f"  [OK] {vid:6s} {codec_name} {actual_dur:5.2f}s {out_mp4.stat().st_size//1024:4d}KB scroll={max_scroll:3d}px sha={sha256[:12]}")
    return rec


def main() -> None:
    problems = {p["id"]: p for p in json.loads(GT_PATH.read_text(encoding="utf-8"))}
    manifest = []
    for spec in VIDEO_SPECS:
        manifest.append(render_one(spec, problems[spec["pid"]]))
    out = VID_DIR / "manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    short_n = sum(1 for m in manifest if m["duration"] <= 12)
    long_n = sum(1 for m in manifest if m["duration"] > 12)
    print(f"\nGenerated {len(manifest)} H.264 MP4 videos (short<=12s: {short_n}, long>12s: {long_n}) -> {out}")


if __name__ == "__main__":
    main()
