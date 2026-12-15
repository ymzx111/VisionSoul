"""基于 40 道标准 C 填空题生成识图测试素材（基础清晰截图 + 复杂图片变体 + 录屏变体）与映射清单。"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BENCH_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BENCH_DIR / "assets"
BASE_DIR = ASSETS_DIR / "base_40"
VAR_DIR = ASSETS_DIR / "variants"
VID_DIR = ASSETS_DIR / "videos"

CIRCLED = {1: "①", 2: "②", 3: "③", 4: "④", 5: "⑤"}


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_code_image(
    lines: list[str],
    out_path: Path,
    font_size: int = 20,
    bg=(255, 255, 255),
    fg=(25, 25, 25),
    comment_fg=(160, 160, 160),
    padding: int = 24,
    blur: float = 0.0,
    rotate: float = 0.0,
) -> None:
    font = load_font(font_size)
    line_h = int(font_size * 1.45)
    max_chars = max((len(l) for l in lines), default=40)
    width = max(720, int(max_chars * font_size * 0.65) + padding * 2)
    height = max(240, len(lines) * line_h + padding * 2)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    y = padding
    for line in lines:
        if "//" in line and comment_fg != fg:
            idx = line.index("//")
            code_part, cmt_part = line[:idx], line[idx:]
            draw.text((padding, y), code_part, fill=fg, font=font)
            bbox = draw.textbbox((padding, y), code_part, font=font)
            draw.text((bbox[2], y), cmt_part, fill=comment_fg, font=font)
        else:
            draw.text((padding, y), line, fill=fg, font=font)
        y += line_h
    if blur > 0:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur))
    if abs(rotate) > 0.01:
        img = img.rotate(rotate, expand=True, fillcolor=bg)
    img.save(out_path)


def render_filled_with_end_labels(template: str, answers: dict[str, str], use_circled: bool = False) -> list[str]:
    import re
    out_lines = []
    for line in template.splitlines():
        found = re.findall(r"/\*\[(\d+)\]\*/", line)
        new_line = line
        for k in found:
            new_line = new_line.replace(f"/*[{k}]*/", answers[str(k)])
        if found:
            if use_circled:
                tag = " ".join(f"// 填空题{CIRCLED.get(int(k), k)}" for k in found)
            else:
                tag = " ".join(f"// 填空{k}" for k in found)
            new_line = f"{new_line}  {tag}"
        out_lines.append(new_line)
    return out_lines


def render_blank_lines(template: str) -> list[str]:
    import re
    out_lines = []
    for line in template.splitlines():
        out_lines.append(re.sub(r"/\*\[(\d+)\]\*/", lambda m: f"___({m.group(1)})___", line))
    return out_lines


def main() -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    VID_DIR.mkdir(parents=True, exist_ok=True)

    problems = json.loads((BENCH_DIR / "problems_40.json").read_text(encoding="utf-8"))
    attempts = json.loads((BENCH_DIR / "attempts_120.json").read_text(encoding="utf-8"))
    att_by_pid = {a["problem_id"]: a for a in attempts if a["group"] == "B"}  # 取B组(5错2)作为默认错题图

    manifest = {"base_40": [], "variants": [], "videos": []}

    # 1. 40道题基础清晰截图（已填写B组作答 + 行尾数字标号）
    for p in problems:
        pid = p["id"]
        att = att_by_pid[pid]
        lines = [f"// {pid} {p['title']}"] + render_filled_with_end_labels(p["template"], att["answers"], use_circled=False)
        out = BASE_DIR / f"{pid}_clear.png"
        render_code_image(lines, out, font_size=20)
        manifest["base_40"].append({
            "problem_id": pid,
            "attempt_id": att["attempt_id"],
            "file": str(out.relative_to(BENCH_DIR)),
            "variant": "clear_filled_end_label",
            "wrong_slots": att["wrong_slots"],
        })

    # 2. 代表性复杂图片变体（覆盖全部10种图片形式）
    p_map = {p["id"]: p for p in problems}
    variant_specs = [
        ("C01", "small_font", dict(font_size=13), False, False),
        ("C03", "light_end_label", dict(font_size=19, comment_fg=(205, 205, 205)), False, False),
        ("C23", "circled_labels", dict(font_size=20), True, False),
        ("C38", "two_blanks_same_line", dict(font_size=20), True, False),
        ("C37", "filled_with_end_label", dict(font_size=20), True, False),
        ("C14", "blank_template", dict(font_size=20), False, True),
        ("C28", "blur_and_tilt", dict(font_size=19, blur=1.1, rotate=2.2), True, False),
    ]
    for pid, vname, kwargs, circled, is_blank in variant_specs:
        p = p_map[pid]
        att = att_by_pid[pid]
        if is_blank:
            lines = [f"// {pid} {p['title']} (空白题)"] + render_blank_lines(p["template"])
        else:
            lines = [f"// {pid} {p['title']}"] + render_filled_with_end_labels(p["template"], att["answers"], use_circled=circled)
        out = VAR_DIR / f"{pid}_{vname}.png"
        render_code_image(lines, out, **kwargs)
        manifest["variants"].append({
            "problem_id": pid,
            "attempt_id": None if is_blank else att["attempt_id"],
            "file": str(out.relative_to(BENCH_DIR)),
            "variant": vname,
            "wrong_slots": [] if is_blank else att["wrong_slots"],
        })

    # 上下两张截图拼接（C37 拆成 top / bottom 两张）
    p37 = p_map["C37"]
    a37 = att_by_pid["C37"]
    lines37 = render_filled_with_end_labels(p37["template"], a37["answers"], use_circled=True)
    mid = len(lines37) // 2
    render_code_image(lines37[:mid], VAR_DIR / "C37_split_top.png", font_size=20)
    render_code_image(lines37[mid:], VAR_DIR / "C37_split_bottom.png", font_size=20)
    manifest["variants"].append({
        "problem_id": "C37",
        "attempt_id": a37["attempt_id"],
        "file": ["assets/variants/C37_split_top.png", "assets/variants/C37_split_bottom.png"],
        "variant": "vertical_split_two_images",
        "wrong_slots": a37["wrong_slots"],
    })

    # 多栏代码截图（左右两栏合并为一张图：C23）
    p23 = p_map["C23"]
    a23 = att_by_pid["C23"]
    lines23 = render_filled_with_end_labels(p23["template"], a23["answers"], use_circled=True)
    half = len(lines23) // 2
    left_img = VAR_DIR / "_tmp_left.png"
    right_img = VAR_DIR / "_tmp_right.png"
    render_code_image(lines23[:half], left_img, font_size=18)
    render_code_image(lines23[half:], right_img, font_size=18)
    im_l, im_r = Image.open(left_img), Image.open(right_img)
    combo = Image.new("RGB", (im_l.width + im_r.width + 20, max(im_l.height, im_r.height)), (240, 240, 240))
    combo.paste(im_l, (0, 0))
    combo.paste(im_r, (im_l.width + 20, 0))
    multi_out = VAR_DIR / "C23_two_column.png"
    combo.save(multi_out)
    left_img.unlink(missing_ok=True)
    right_img.unlink(missing_ok=True)
    manifest["variants"].append({
        "problem_id": "C23",
        "attempt_id": a23["attempt_id"],
        "file": str(multi_out.relative_to(BENCH_DIR)),
        "variant": "multi_column",
        "wrong_slots": a23["wrong_slots"],
    })

    # 3. 录屏素材（静态、慢速滚动、快速滚动）——使用本机 ffmpeg 生成（若可用）
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        src_img = BASE_DIR / "C37_clear.png"
        # 静态录屏 4s
        static_mp4 = VID_DIR / "C37_static.mp4"
        subprocess.run(
            [ffmpeg, "-y", "-loop", "1", "-i", str(src_img), "-t", "4", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(static_mp4)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        if static_mp4.exists():
            manifest["videos"].append({"problem_id": "C37", "attempt_id": "C37-B", "file": str(static_mp4.relative_to(BENCH_DIR)), "variant": "static_recording"})

        # 慢速滚动 & 快速滚动：生成长图后用 crop 表达式滚动
        im = Image.open(src_img)
        tall = Image.new("RGB", (im.width, im.height + 240), (255, 255, 255))
        tall.paste(im, (0, 120))
        tall_path = VID_DIR / "_tmp_tall.png"
        tall.save(tall_path)
        view_h = max(240, (im.height // 2) * 2)
        view_w = (im.width // 2) * 2
        for vname, dur in (("slow_scroll", "8"), ("fast_scroll", "3")):
            mp4 = VID_DIR / f"C37_{vname}.mp4"
            vf = f"crop={view_w}:{view_h}:0:'min(ih-{view_h},t*(ih-{view_h})/{dur})'"
            subprocess.run(
                [ffmpeg, "-y", "-loop", "1", "-i", str(tall_path), "-t", dur, "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            if mp4.exists():
                manifest["videos"].append({"problem_id": "C37", "attempt_id": "C37-B", "file": str(mp4.relative_to(BENCH_DIR)), "variant": vname})
        tall_path.unlink(missing_ok=True)

    (ASSETS_DIR / "assets_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Assets generated: base_40={len(manifest['base_40'])}, variants={len(manifest['variants'])}, videos={len(manifest['videos'])}")


if __name__ == "__main__":
    main()
