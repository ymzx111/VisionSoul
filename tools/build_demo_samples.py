"""生成 VisionSoul 可公开分发的离线演示素材与内容哈希清单（无隐私数据，明确标注模拟响应）。"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import av
from PIL import Image, ImageDraw, ImageFont

from app.services.images import code_image_bytes

DEMO_DIR = ROOT / "demo_samples"
DEMO_DIR.mkdir(parents=True, exist_ok=True)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\consola.ttf",
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def render_canvas(title: str, lines: list[str], *, dark: bool = False, font_size: int = 24) -> Image.Image:
    w, h = 1280, 720
    bg = (24, 26, 31) if dark else (255, 255, 255)
    fg = (220, 224, 232) if dark else (30, 34, 42)
    title_fg = (120, 190, 255) if dark else (20, 80, 160)
    tag_fg = (125, 196, 132) if dark else (52, 126, 68)
    lno_fg = (100, 108, 122) if dark else (150, 158, 170)

    font = load_font(font_size)
    t_font = load_font(max(18, font_size - 2))
    im = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(im)
    y = 32
    draw.text((40, y), title, fill=title_fg, font=t_font)
    y += int(font_size * 1.8)
    draw.line([(40, y), (w - 40, y)], fill=(70, 76, 88) if dark else (215, 220, 228), width=2)
    y += 24
    lh = int(font_size * 1.65)
    for idx, line in enumerate(lines, 1):
        draw.text((40, y), f"{idx:2d}", fill=lno_fg, font=font)
        if "# 填空题" in line:
            code_part, tag_part = line.split("# 填空题", 1)
            draw.text((92, y), code_part, fill=fg, font=font)
            bbox = draw.textbbox((92, y), code_part, font=font)
            draw.text((max(bbox[2] + 16, 680), y), "# 填空题" + tag_part, fill=tag_fg, font=font)
        else:
            draw.text((92, y), line, fill=fg, font=font)
        y += lh
    return im


def build_c_video() -> tuple[Path, list[str]]:
    title = "C语言完整编程题（演示样例）：输入整数 n 和 n 个整数，计算所有偶数的总和并输出“偶数和: X”。"
    lines = [
        "题目要求：",
        "1. 第一行输入正整数 n (1 <= n <= 50)。",
        "2. 第二行输入 n 个整数，以空格分隔。",
        "3. 计算其中所有偶数（x % 2 == 0）之和。",
        "4. 输出格式：偶数和: <总和>",
        "",
        "示例输入：",
        "5",
        "1 2 3 4 6",
        "示例输出：",
        "偶数和: 12",
    ]
    canvas = render_canvas(title, lines, dark=False, font_size=26)
    mp4_path = DEMO_DIR / "c_video_sum.mp4"
    container = av.open(str(mp4_path), mode="w")
    stream = container.add_stream("h264", rate=15)
    stream.width, stream.height = 1280, 720
    stream.pix_fmt = "yuv420p"
    for _ in range(8 * 15):
        vf = av.VideoFrame.from_image(canvas)
        for pkt in stream.encode(vf):
            container.mux(pkt)
    for pkt in stream.encode():
        container.mux(pkt)
    container.close()

    # 通过真实 FastAPI TestClient 上传并截获实际送入模型的抽帧字节 SHA-256
    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.main import app
    from app.services.deepseek import DeepSeekClient, DeepSeekError
    import os

    captured: set[str] = set()
    orig_complete = DeepSeekClient.complete

    def _probe(self, messages, *args, **kwargs):
        for msg in messages:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    url = str((part.get("image_url") or {}).get("url") or "")
                    if ";base64," in url:
                        captured.add(hashlib.sha256(base64.b64decode(url.split(";base64,", 1)[1])).hexdigest())
        raise DeepSeekError("probe-stop", 418)

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        old_env = {k: os.environ.get(k) for k in ("MISTAKE_PROFILE", "AUDIO_ENABLED", "CHAT_DATABASE_PATH", "VIDEO_STORAGE_DIR", "IMAGE_STORAGE_DIR", "LOCAL_SOURCE_WORKSPACE", "DEEPSEEK_API_KEY")}
        os.environ.update(
            MISTAKE_PROFILE="test",
            AUDIO_ENABLED="false",
            DEEPSEEK_API_KEY="probe",
            CHAT_DATABASE_PATH=str(td / "chat.sqlite3"),
            VIDEO_STORAGE_DIR=str(td / "videos"),
            IMAGE_STORAGE_DIR=str(td / "images"),
            LOCAL_SOURCE_WORKSPACE=str(td / "workspace"),
        )
        get_settings.cache_clear()
        DeepSeekClient.complete = _probe
        try:
            with TestClient(app, base_url="http://127.0.0.1:8765") as client:
                hdr = {"Origin": "http://127.0.0.1:8765"}
                with mp4_path.open("rb") as f:
                    up = client.post("/api/videos", headers=hdr, files={"file": (mp4_path.name, f, "video/mp4")})
                up.raise_for_status()
                vid = up.json()["video_id"]
                resp = client.post("/api/chat/messages", headers=hdr, json={"request_id": "1" * 32, "message": "", "space": "work", "video_id": vid, "open_in_ide": False})
                print("  [PROBE]", resp.status_code, resp.text[:160])
        finally:
            DeepSeekClient.complete = orig_complete
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            get_settings.cache_clear()
    return mp4_path, sorted(captured)


def build_python_fill_image() -> tuple[Path, list[str]]:
    title = "题目：输入一行空格分隔的整数，统计其中正数的个数并求正数最大值，按“个数: X 最大值: Y”输出。"
    student_lines = [
        "nums = [int(x) for x in input().split()]  # 填空题①",
        "pos = []",
        "for x in nums:",
        "    if x >= 0:                            # 填空题②",
        "        pos.append(x)                     # 填空题③",
        "best = pos[0]",
        "for v in pos:",
        "    if v < best:                          # 填空题④",
        "        best = v",
        'print(f"个数: {len(pos)} 最大值: {best}")   # 填空题⑤',
    ]
    im = render_canvas(title, student_lines, dark=True, font_size=24)
    png_path = DEMO_DIR / "python_fill_5_2.png"
    im.save(png_path)
    raw = png_path.read_bytes()
    hashes = sorted({
        hashlib.sha256(raw).hexdigest(),
        hashlib.sha256(code_image_bytes(raw, labels_only=False)).hexdigest(),
        hashlib.sha256(code_image_bytes(raw, labels_only=True)).hexdigest(),
    })
    return png_path, hashes


C_VIDEO_REPLY = json.dumps({
    "summary": "【离线演示·预存模拟响应】C语言编程题：输入正整数 n 和 n 个整数，计算所有偶数之和并按「偶数和: X」格式输出。",
    "observations": [
        {"frame_index": 1, "keywords": ["C语言", "偶数求和", "标准输入"], "description": "清晰展示 C 语言编程题：第一行输入正整数 n (1 <= n <= 50)，第二行输入 n 个整数，计算所有偶数之和，输出格式为「偶数和: <总和>」，示例输入 5 / 1 2 3 4 6 输出 偶数和: 12。"}
    ],
    "reply": """[题意核对]{"输入来源与字段":"标准输入，第一行整数 n，第二行 n 个整数","字段分隔符":"空白","输入样例结构":"原题样例：第一行 n，第二行空格分隔的 n 个整数，无表头","异常与边界规则":"读取失败则提前返回","计算与统计口径":"筛选满足 x % 2 == 0 的偶数并累加总和","输出格式要求":"控制台输出 偶数和: X 并换行"}
[语言: C语言]
[文件名: main.c]
```c
#include <stdio.h>

int main(void) {
    // 读取整数个数 n
    int n, x, sum = 0;
    if (scanf("%d", &n) != 1) {
        return 0;
    }
    // 逐个读取并累加偶数
    for (int i = 0; i < n; i++) {
        scanf("%d", &x);
        if (x % 2 == 0) {
            sum += x;
        }
    }
    // 按题目要求格式输出结果
    printf("偶数和: %d\\n", sum);
    return 0;
}
```
```visionsoul-cases
[
  {"name": "示例输入", "stdin": "5\\n1 2 3 4 6\\n", "expected": "偶数和: 12"},
  {"name": "含负数与零", "stdin": "4\\n-4 3 0 7\\n", "expected": "偶数和: -4"}
]
```
【离线演示·预存模拟响应，WASI 沙箱实时编译运行】已按题面生成 C 语言偶数求和程序。"""
}, ensure_ascii=False)

_PY_FILL_JSON = json.dumps({
    "language": "python",
    "raw_source": (
        "nums = [int(x) for x in input().split()]  # 填空题①\n"
        "pos = []\n"
        "for x in nums:\n"
        "    if x >= 0:                            # 填空题②\n"
        "        pos.append(x)                     # 填空题③\n"
        "best = pos[0]\n"
        "for v in pos:\n"
        "    if v < best:                          # 填空题④\n"
        "        best = v\n"
        'print(f"个数: {len(pos)} 最大值: {best}")   # 填空题⑤'
    ),
    "references": {
        "1": "nums = [int(x) for x in input().split()]",
        "2": "    if x > 0:",
        "3": "        pos.append(x)",
        "4": "    if v > best:",
        "5": 'print(f"个数: {len(pos)} 最大值: {best}")',
    },
}, ensure_ascii=False)

_PY_CASES_JSON = json.dumps([
    {"name": "含零与负数", "stdin": "-3 0 5 2 9\n", "expected": "个数: 3 最大值: 9"},
    {"name": "递增正数", "stdin": "1 4 7\n", "expected": "个数: 3 最大值: 7"},
], ensure_ascii=False)

PY_FILL_REPLY = f"""[题意核对]{{"输入来源与字段":"标准输入，一行整数","字段分隔符":"空白","输入样例结构":"题干：一行空格分隔的整数，无表头","异常与边界规则":"题目保证至少有一个正数","计算与统计口径":"筛选严格大于 0 的正数，统计个数并求最大值","输出格式要求":"控制台输出 个数: X 最大值: Y 并换行"}}
[语言: Python]
[文件名: main.py]
```python
# 读取一行空格分隔的整数
nums = [int(x) for x in input().split()]
pos = []
# 仅筛选严格大于 0 的正数
for x in nums:
    if x > 0:
        pos.append(x)
# 遍历正数列表求最大值
best = pos[0]
for v in pos:
    if v > best:
        best = v
# 按题目格式输出正数个数与最大值
print(f"个数: {{len(pos)}} 最大值: {{best}}")
```
```visionsoul-cases
{_PY_CASES_JSON}
```

【离线演示·预存模拟响应，WASI 沙箱实时编译运行】

一、题意与整体思路
本题要求从一行整数中筛选出所有正数（大于 0），统计个数并找出最大值。

二、分代码块逐段精讲
1. 第②空应判断 `x > 0`，原答 `x >= 0` 会把 0 误计为正数。
2. 第④空应判断 `v > best`，原答 `v < best` 会把最大值求成最小值。

三、样例执行过程推演
输入 `-3 0 5 2 9` 时，正数为 `[5, 2, 9]`，共 3 个，最大值为 9，输出 `个数: 3 最大值: 9`。

四、初学者易错点拆解
0 不是正数；求最大值时比较方向不能写成 `<`。

[图片填空]{_PY_FILL_JSON}
"""


def main() -> None:
    c_path, c_hashes = build_c_video()
    p_path, p_hashes = build_python_fill_image()
    manifest = {
        "notice": "离线演示清单：所有模型回复均为人工构造的模拟响应，仅用于无网无密钥离线演示；WASI 沙箱编译与运行均为实时执行。",
        "samples": [
            {
                "id": "demo_c_video_sum",
                "title": "C语言完整编程题视频（偶数求和）",
                "file": c_path.name,
                "file_sha256": hashlib.sha256(c_path.read_bytes()).hexdigest(),
                "source": "自拟无隐私演示素材 + 人工模拟响应",
                "language": "c",
                "mode": "solve",
                "expected_wrong": [],
                "image_sha256_list": c_hashes,
                "simulated_reply": C_VIDEO_REPLY,
            },
            {
                "id": "demo_py_fill_5_2",
                "title": "Python五空错两空代码图（正数统计与最大值）",
                "file": p_path.name,
                "file_sha256": hashlib.sha256(p_path.read_bytes()).hexdigest(),
                "source": "自拟无隐私演示素材 + 人工模拟响应",
                "language": "python",
                "mode": "explain",
                "expected_wrong": [2, 4],
                "image_sha256_list": p_hashes,
                "simulated_reply": PY_FILL_REPLY,
            },
        ],
    }
    (DEMO_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DEMO OK] {c_path.name} ({len(c_hashes)} frame hashes) | {p_path.name} ({len(p_hashes)} img hashes)")


if __name__ == "__main__":
    main()
