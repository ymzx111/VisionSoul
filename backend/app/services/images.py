"""图片内容验证、规范化保存及按标识查找。"""

import re
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from app.core.config import Settings

FORMATS = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "WEBP": ("webp", "image/webp")}


class ImageUploadError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class SavedImage:
    image_id: str
    media_type: str
    size_bytes: int
    width: int
    height: int


def save_image(data: bytes, settings: Settings) -> SavedImage:
    """不信任文件名/MIME；解码后重新编码，移除 EXIF、尾随内容等元数据。"""
    if not data:
        raise ImageUploadError("图片内容为空。")
    if len(data) > settings.upload_max_bytes:
        raise ImageUploadError("图片超过大小限制。", 413)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                image_format = image.format
                if image_format not in FORMATS:
                    raise ImageUploadError("只支持 JPG、PNG 和 WebP 图片。", 415)
                width, height = image.size
                if (
                    max(width, height) > settings.image_max_dimension
                    or width * height > settings.image_max_pixels
                ):
                    raise ImageUploadError("图片分辨率过大，请缩小后上传。", 413)
                if getattr(image, "is_animated", False):
                    raise ImageUploadError("当前仅支持静态图片。")
                image.verify()

            with Image.open(BytesIO(data)) as source:
                source.load()
                oriented = ImageOps.exif_transpose(source)
                mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
                if image_format == "JPEG":
                    mode = "RGB"
                pixels = oriented.convert(mode)
                # 新建像素画布，防止原文件 info/exif 在保存时被自动沿用。
                clean = Image.new(mode, pixels.size)
                clean.paste(pixels)
                buffer = BytesIO()
                options = {"quality": 90} if image_format in {"JPEG", "WEBP"} else {}
                clean.save(buffer, format=image_format, **options)
                encoded = buffer.getvalue()
                width, height = clean.size
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise ImageUploadError("图片分辨率过大，请缩小后上传。", 413) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
        if isinstance(exc, ImageUploadError):
            raise
        raise ImageUploadError("文件不是有效图片，或图片已经损坏。") from exc

    if len(encoded) > settings.upload_max_bytes:
        raise ImageUploadError("处理后的图片超过大小限制，请缩小后上传。", 413)

    extension, media_type = FORMATS[image_format]
    image_id = uuid4().hex
    directory = settings.image_storage_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{image_id}.{extension}"
    # 打开失败时不删除文件，避免极端情况下 UUID 碰撞导致删除已有图片。
    target = destination.open("xb")
    try:
        with target:
            target.write(encoded)
    except OSError:
        # 清理由本次写入留下的不完整文件。
        destination.unlink(missing_ok=True)
        raise
    return SavedImage(image_id, media_type, len(encoded), width, height)


def find_image(image_id: str, settings: Settings) -> tuple[Path, str] | None:
    if not re.fullmatch(r"[0-9a-f]{32}", image_id):
        return None
    directory = settings.image_storage_dir.resolve()
    for extension, media_type in FORMATS.values():
        candidate = directory / f"{image_id}.{extension}"
        if candidate.is_file() and not candidate.is_symlink() and candidate.resolve().parent == directory:
            return candidate, media_type
    return None


def _enlarge_faint_labels(view):
    """Enlarge isolated faint suffixes in empty margins without moving code rows."""
    gray = view.convert("L")
    hist = gray.histogram()
    bg = max(range(256), key=hist.__getitem__)
    if bg < 205 or hist[bg] < gray.width * gray.height * .45:
        return False
    ink = gray.point(lambda x: 255 if x < bg - 22 else 0)
    _, rows = ink.getprojection()
    labels = []
    for band in re.finditer(b"\x01+", bytes(rows)):
        top, bottom = band.span()
        h = bottom - top
        if not 5 <= h <= 18:
            continue
        strip = ink.crop((0, top, gray.width, bottom))
        cols = bytes(strip.getprojection()[0]).rstrip(b"\x00")
        gaps = list(re.finditer(b"\x00{6,}", cols))
        if not gaps or not gaps[-1].start():
            continue
        left, right = gaps[-1].end(), len(cols)
        if not h <= right-left <= 12*h or left < 3*h:
            continue
        box = (left, top, right, bottom)
        _, dy, _, end = strip.crop((left, 0, right, h)).getbbox()
        bottom, top = top + end, top + dy
        darkest = gray.crop(box).getextrema()[0]
        if not bg-145 <= darkest <= bg-35 or gray.crop((0, top, left, bottom)).getextrema()[0] >= darkest-25:
            continue
        if min(channel[0] for channel in view.crop(box).getextrema()) < darkest-45:
            continue
        labels.append((top, bottom, left, right, darkest))
        if len(labels) > 30:
            return False
    if len(labels) < 2:
        return False
    changed = False
    for i, (top, bottom, left, right, darkest) in enumerate(labels):
        center = (top + bottom)//2
        h = bottom-top
        max_h = max(h + 2, round(h * 1.35))
        height = min(max_h, 2*center, 2*(gray.height-center),
                     top-labels[i-1][1]+h-2 if i else max_h,
                     labels[i+1][0]-bottom+h-2 if i+1 < len(labels) else max_h)
        for size in range(height, h, -1):
            width = round((right-left)*size/h)
            y = center-size//2
            if left+width > gray.width or ink.crop((left, y, left+width, y+size)).getbbox() != (0, top-y, right-left, bottom-y):
                continue
            patch = gray.crop((left, top, right, bottom)).point(
                lambda x: bg - (bg-x)*(bg-16)/(bg-darkest))
            patch = ImageOps.expand(patch, border=1, fill=bg)
            view.paste(patch.resize((width, size), Image.Resampling.LANCZOS), (left, y))
            changed = True
            break
    return changed


def has_faint_end_labels(image_id: str, settings: Settings) -> bool:
    """只读检测图片是否存在分离的行尾浅色标记，用于拦截低细节首读漏报 [图片填空]。"""
    found = find_image(image_id, settings)
    if not found:
        return False
    path, _ = found
    try:
        with Image.open(path) as source:
            if max(source.size) > 2400:
                return False
            oriented = ImageOps.exif_transpose(source).convert("RGBA")
            white = Image.new("RGBA", oriented.size, "white")
            white.alpha_composite(oriented)
            return _enlarge_faint_labels(white.convert("RGB"))
    except Exception:
        return False


def code_image_bytes(data: bytes, *, labels_only=False) -> bytes:
    """Make a bounded reading view while retaining the stored original image."""
    with Image.open(BytesIO(data)) as source:
        if labels_only and max(source.size) > 2400:
            return data
        oriented = ImageOps.exif_transpose(source).convert("RGBA")
        white = Image.new("RGBA", oriented.size, "white")
        white.alpha_composite(oriented)
        view = white.convert("RGB")
        width, height = view.size
        enhanced = max(width, height) <= 2400 and _enlarge_faint_labels(view)
        if labels_only:
            if not enhanced:
                return data
            buffer = BytesIO()
            view.save(buffer, format="PNG")
            return buffer.getvalue()
        scale = min(2.0, 2400 / max(width, height))
        view = view.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)
        view = ImageOps.autocontrast(view, cutoff=0.2)
        view = view.filter(ImageFilter.UnsharpMask(radius=1, percent=110, threshold=3))
        buffer = BytesIO()
        view.save(buffer, format="PNG")
        return buffer.getvalue()

def numbered_comment_rows(image_id, settings, count, line_count):
    """Independent row check for a uniform gutter and aligned green end comments."""
    from PIL import ImageChops

    found = find_image(image_id, settings)
    if not found or not 3 <= count <= 20 or line_count < 6:
        return None

    def bands(mask):
        rows = mask.resize((1, mask.height), Image.Resampling.BOX)
        spans = []
        for y in range(rows.height):
            if rows.getpixel((0, y)) < 3:
                continue
            if not spans or y > spans[-1][1] + 2:
                spans.append([y, y])
            spans[-1][1] = y
        return [(a, b) for a, b in spans if b-a >= 5]

    try:
        with Image.open(found[0]) as source:
            if max(source.size) > 2800:
                return None
            im = ImageOps.exif_transpose(source).convert("RGB")
        w, h = im.size
        red, green, blue = im.split()
        tags = ImageChops.subtract(green, ImageChops.lighter(red, blue)).point(
            lambda v: 255 if v >= 20 else 0)
        boxes = []
        for a, b in bands(tags):
            box = tags.crop((0, a, w, b+1)).getbbox()
            if box and box[0] > w*.35 and box[2]-box[0] > 3*(b-a):
                boxes.append((box[0], (a+b)/2, box[2]-box[0]))
        if len(boxes) != count or max(v[2] for v in boxes) > 1.15*min(v[2] for v in boxes):
            return None
        # Estimate camera roll from the left edge of the repeated markers.
        x0, y0, _ = boxes[0]
        slope = (boxes[-1][0]-x0)/(boxes[-1][1]-y0)
        if abs(slope) > .06 or any(abs(x-x0-slope*(y-y0)) > 8 for x,y,_ in boxes):
            return None
        gutter = im.convert("L").crop((w//40, 0, w*7//100, h)).point(lambda v: 255 if v < 190 else 0)
        centers = [(a+b)/2 for a,b in bands(gutter)][-line_count:]
        if len(centers) != line_count:
            return None
        step = (centers[-1]-centers[0])/(line_count-1)
        if step < 10 or any(abs(y-centers[0]-i*step) > .18*step for i,y in enumerate(centers)):
            return None
        result = []
        for x,y,width in boxes:
            row = (y+slope*(x+width/2-w*.0475)-centers[0])/step
            if abs(row-round(row)) > .23 or not 0 <= round(row) < line_count:
                return None
            result.append(round(row)+1)
        return result if len(set(result)) == count else None
    except (OSError, ValueError):
        return None
