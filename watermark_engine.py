"""Local PPT/PDF/image conversion and watermarking. No network requests are made."""
from __future__ import annotations

import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pymupdf as fitz
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps
from effect_layers import (EFFECT_MODES, EffectPainter, effect_size, glass_background,
                           glass_asset, moire_asset, png_bytes)

IMAGE_KINDS = frozenset({"PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF", "ICO", "AVIF",
                         "JPEG2000", "MPO", "TGA", "PCX", "PPM", "DDS"})


class Cancelled(Exception):
    pass


class PasswordRequired(Exception):
    pass


@dataclass(frozen=True)
class DocumentInfo:
    source: str
    pdf: str
    kind: str
    pages: int
    password: str = ""
    image_pages: tuple[str, ...] = ()  # cached, oriented, full-resolution RGBA PNGs


@dataclass(frozen=True)
class WatermarkSettings:
    mode: str = "text"
    text: str = "内部资料 · 请勿外传"
    font_path: str = ""
    font_size: int = 38
    color: str = "#536580"
    image_path: str = ""
    image_width: int = 30  # percent of the visible page width, before rotation
    opacity: int = 20
    angle: int = -30  # clockwise degrees in the displayed page
    position: str = "center"
    tiled: bool = False
    gap: int = 48  # PDF points
    margin: int = 24
    image_tint: bool = False


@dataclass
class WatermarkLayer:
    uid: str = field(default_factory=lambda: uuid.uuid4().hex)
    mode: str = "text"
    text: str = "内部资料 · 请勿外传"
    font_path: str = ""
    font_size: int = 38
    color: str = "#536580"
    image_path: str = ""
    image_width: int = 25
    opacity: int = 25
    angle: int = -30
    x: float = 0.5
    y: float = 0.5
    repeat: str = "none"
    density: int = 5
    page_index: int | None = None
    tint_image: bool = False
    glass_length: float = 60
    glass_height: float = 10
    glass_radius: float = 16
    glass_blur: float = 12
    moire_pattern: str = 'rings'
    moire_spread: int = 35
    moire_frequency: int = 56
    moire_angle: float = 5
    moire_difference: float = 3
    moire_line_width: int = 14
    moire_phase: int = 50


@dataclass
class WatermarkStyle:
    name: str = "默认样式"
    layers: list[WatermarkLayer] = field(default_factory=lambda: [WatermarkLayer(
        text="样稿", font_size=8, opacity=25, angle=-45, x=0.451, y=0.542,
        repeat="stagger", density=10, page_index=None)])


def default_layer(mode: str) -> WatermarkLayer:
    if mode == 'text':
        return WatermarkStyle().layers[0]
    if mode == 'image':
        return WatermarkLayer(mode='image', angle=0, opacity=35)
    if mode == 'glass':
        return WatermarkLayer(mode='glass', angle=0, opacity=85, color='#c9dcf5', x=.5, y=.75)
    if mode == 'moire':
        return WatermarkLayer(mode='moire', angle=-25, opacity=24, color='#536580')
    raise ValueError('水印类型无效。')


def layer_painter(layer: WatermarkLayer) -> WatermarkPainter:
    if layer.mode in EFFECT_MODES:
        return EffectPainter(layer)
    return WatermarkPainter(WatermarkSettings(mode=layer.mode, text=layer.text,
        font_path=layer.font_path, font_size=layer.font_size, color=layer.color,
        image_path=layer.image_path, image_width=layer.image_width,
        opacity=layer.opacity, angle=layer.angle, image_tint=layer.tint_image))


def layer_size(layer: WatermarkLayer, painter: WatermarkPainter,
               page_width: float, page_height: float) -> tuple[float, float]:
    if layer.mode in EFFECT_MODES:
        return effect_size(layer, page_width, page_height)
    if layer.mode == "text":
        width, height = painter.asset.width / painter.SCALE, painter.asset.height / painter.SCALE
    else:
        factor = page_width * layer.image_width / 100 / painter.unrotated_size[0]
        width, height = painter.asset.width * factor, painter.asset.height * factor
    # Preserve the requested size; page/image boundaries crop any overhang.
    return max(0.1, width), max(0.1, height)


def layer_centers(layer: WatermarkLayer, page_width: float, page_height: float,
                  width: float, height: float) -> list[tuple[float, float]]:
    if layer.mode == 'moire':
        return [(page_width / 2, page_height / 2)]
    center_x, center_y = layer.x * page_width, layer.y * page_height
    if layer.repeat == "none":
        return [(center_x, center_y)] if center_x + width / 2 > 0 and center_x - width / 2 < page_width and \
            center_y + height / 2 > 0 and center_y - height / 2 < page_height else []
    if layer.repeat not in ("grid", "stagger", "diagonal"):
        raise ValueError("水印排列方式无效。")
    gap = 22 * (11 - max(1, min(10, layer.density)))
    step_x, step_y = width + gap, height + gap
    centers = []
    diagonal = layer.repeat == "diagonal"
    theta = math.radians(layer.angle) if diagonal else 0
    cosine, sine = math.cos(theta), math.sin(theta)
    # Project the expanded page into the lattice axes. This also covers the
    # page when the manually positioned pattern origin lies outside it.
    corners = [(x - center_x, y - center_y)
               for x in (-width / 2, page_width + width / 2)
               for y in (-height / 2, page_height + height / 2)]
    us = [cosine * x + sine * y for x, y in corners]
    vs = [-sine * x + cosine * y for x, y in corners]
    for row in range(math.floor(min(vs) / step_y) - 1, math.ceil(max(vs) / step_y) + 2):
        offset = step_x / 2 if layer.repeat in ("stagger", "diagonal") and row % 2 else 0
        for column in range(math.floor((min(us) - offset) / step_x) - 1,
                            math.ceil((max(us) - offset) / step_x) + 2):
            u, v = column * step_x + offset, row * step_y
            x = center_x + cosine * u - sine * v
            y = center_y + sine * u + cosine * v
            if x + width / 2 > 0 and x - width / 2 < page_width and \
                    y + height / 2 > 0 and y - height / 2 < page_height:
                centers.append((x, y))
                if len(centers) > 4000:
                    raise ValueError("水印密度过高，请减少密度或增大水印。")
    return centers


class StylePainter:
    def __init__(self, style: WatermarkStyle):
        self.layers = [(layer, layer_painter(layer)) for layer in style.layers]

    def apply(self, page: fitz.Page, page_index: int = 0):
        width, height = page.rect.width, page.rect.height
        for layer, painter in self.layers:
            if layer.page_index is not None and layer.page_index != page_index:
                continue
            if layer.mode in EFFECT_MODES:
                scale = min(3.0, 2400 / max(width, height))
                if layer.mode == 'glass':
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                    background = Image.frombytes('RGB', (pixmap.width, pixmap.height), pixmap.samples).convert('RGBA')
                else:
                    background = Image.new('RGBA', (max(1, math.ceil(width * scale)), max(1, math.ceil(height * scale))))
                try:
                    for cx, cy, mark_width, mark_height, mark in layer_assets(layer, background, width, height):
                        try:
                            target = fitz.Rect(cx - mark_width / 2, cy - mark_height / 2,
                                               cx + mark_width / 2, cy + mark_height / 2) * page.derotation_matrix
                            page.insert_image(target, stream=png_bytes(mark), overlay=True,
                                              keep_proportion=False, rotate=page.rotation)
                        finally:
                            mark.close()
                finally:
                    background.close()
                continue
            mark_width, mark_height = layer_size(layer, painter, width, height)
            for cx, cy in layer_centers(layer, width, height, mark_width, mark_height):
                target = fitz.Rect(cx - mark_width / 2, cy - mark_height / 2,
                                   cx + mark_width / 2, cy + mark_height / 2) * page.derotation_matrix
                painter.xref = page.insert_image(target, stream=painter.stream if not painter.xref else None,
                    xref=painter.xref, overlay=True, keep_proportion=True, rotate=page.rotation)


def make_painter(settings: WatermarkSettings | WatermarkStyle):
    return StylePainter(settings) if isinstance(settings, WatermarkStyle) else WatermarkPainter(settings)


def layer_assets(layer, background, page_width, page_height, include_anchor=False, glass_base=None):
    """Yield positioned pixel assets with the same geometry for preview and export."""
    painter = layer_painter(layer)
    width, height = layer_size(layer, painter, page_width, page_height)
    centers = layer_centers(layer, page_width, page_height, width, height)
    anchor = (layer.x * page_width, layer.y * page_height)
    if include_anchor and layer.mode != 'moire' and not any(abs(x-anchor[0]) < .01 and abs(y-anchor[1]) < .01 for x,y in centers):
        centers.append(anchor)
    sx, sy = background.width / page_width, background.height / page_height
    if layer.mode == 'moire':
        yield page_width / 2, page_height / 2, width, height, moire_asset(layer, background.size, page_width, page_height)
    elif layer.mode == 'glass':
        blurred = glass_base if glass_base is not None else glass_background(layer, background, page_width)
        try:
            for cx, cy in centers:
                yield cx, cy, width, height, glass_asset(layer, blurred, page_width, page_height, cx, cy)
        finally:
            if glass_base is None:
                blurred.close()
    else:
        mark = painter.asset.resize((max(1, round(width * sx)), max(1, round(height * sy))), Image.Resampling.LANCZOS)
        try:
            for cx, cy in centers:
                yield cx, cy, width, height, mark
        finally:
            mark.close()


def composite_layer(image, layer, page_width, page_height, cancel=None):
    for cx, cy, width, height, mark in layer_assets(layer, image, page_width, page_height):
        try:
            check_cancel(cancel)
            left = round(cx * image.width / page_width - mark.width / 2)
            top = round(cy * image.height / page_height - mark.height / 2)
            image.alpha_composite(mark, (left, top))
        finally:
            if layer.mode in EFFECT_MODES:
                mark.close()


def check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled("操作已取消")


def font_choices() -> list[tuple[str, str]]:
    root = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    options = [("微软雅黑", root / "msyh.ttc"), ("黑体", root / "simhei.ttf"),
               ("宋体", root / "simsun.ttc"), ("Arial", root / "arial.ttf"),
               ("苹方", Path("/System/Library/Fonts/PingFang.ttc")),
               ("Noto Sans CJK", Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")),
               ("DejaVu Sans", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))]
    return [(label, str(path)) for label, path in options if path.is_file()]


def detect_kind(path: str | Path) -> str:
    path = Path(path)
    if not path.is_file():
        raise ValueError("文件不存在，或拖入的是文件夹。")
    with path.open("rb") as stream:
        head = stream.read(1024)
    if b"%PDF-" in head:
        return "PDF"
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            if "ppt/presentation.xml" in archive.namelist():
                return "PPTX"
    if head.startswith(bytes.fromhex("D0CF11E0A1B11AE1")) and path.suffix.lower() == ".ppt":
        return "PPT"
    try:
        with Image.open(path) as picture:
            if picture.format in IMAGE_KINDS:
                picture.verify()
                return picture.format
    except (OSError, ValueError, SyntaxError):
        pass
    raise ValueError("无法识别此文件。请使用有效的 PPT、PDF 或 PNG / JPG / WebP / BMP / GIF / TIFF 等图片。")


def open_pdf(path: str, password: str = "") -> fitz.Document:
    document = fitz.open(path)
    try:
        if not document.is_pdf:
            raise ValueError("此文件不是 PDF。")
        if document.needs_pass and not document.authenticate(password):
            raise PasswordRequired("PDF 需要密码，或密码不正确。")
        if document.page_count == 0:
            raise ValueError("PDF 没有可处理的页面。")
        return document
    except Exception:
        document.close()
        raise


def powerpoint_export(source: str, destination: str) -> None:
    """Executed in a separate helper process; disables Office macros."""
    if os.name != "nt":
        raise RuntimeError("PowerPoint 自动转换仅支持 Windows。")
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    application = presentation = None
    previous_security = previous_alerts = None
    try:
        application = win32com.client.DispatchEx("PowerPoint.Application")
        previous_security = application.AutomationSecurity
        previous_alerts = application.DisplayAlerts
        application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        application.DisplayAlerts = 1  # ppAlertsNone
        presentation = application.Presentations.Open(
            str(Path(source).resolve()), ReadOnly=True, Untitled=False, WithWindow=False)
        presentation.SaveAs(str(Path(destination).resolve()), 32)  # ppSaveAsPDF
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if application is not None:
            try:
                if previous_security is not None:
                    application.AutomationSecurity = previous_security
                if previous_alerts is not None:
                    application.DisplayAlerts = previous_alerts
                # PowerPoint can share its automation server with a user's session.
                # Leave the application running if any other presentation is open.
                if application.Presentations.Count == 0:
                    application.Quit()
            except Exception:
                pass
        presentation = application = None
        pythoncom.CoUninitialize()


def find_libreoffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", "C:/Program Files"),
                 os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")):
        candidate = Path(base) / "LibreOffice/program/soffice.exe"
        if candidate.is_file():
            return str(candidate)
    candidate = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return str(candidate) if candidate.is_file() else None


def run_converter(command: list[str], cancel: threading.Event | None,
                  *, office: bool = False, timeout: int = 180) -> str:
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    # A temporary file avoids a full stdout pipe blocking an Office process.
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                              env=environment, **kwargs) as process:
            started = time.monotonic()
            while process.poll() is None:
                if time.monotonic() - started > timeout:
                    process.kill()
                    process.wait()
                    raise RuntimeError("PPT 转换超过 180 秒。请确认文件可正常打开后再重试。")
                # Let PowerPoint finish so its helper can close the presentation.
                if cancel is not None and cancel.is_set() and not office:
                    process.terminate()
                    process.wait()
                    raise Cancelled("操作已取消")
                time.sleep(0.1)
            check_cancel(cancel)
            log.seek(0)
            detail = log.read().decode("utf-8", errors="replace").strip()
            if process.returncode:
                raise RuntimeError(detail[-1800:] or "转换程序执行失败。")
            return detail


def convert_presentation(source: Path, kind: str, directory: Path,
                         cancel: threading.Event | None,
                         progress: Callable[[str], None]) -> Path:
    check_cancel(cancel)
    normalized = source
    suffix = ".pptx" if kind == "PPTX" else ".ppt"
    if source.suffix.lower() != suffix:
        normalized = directory / ("input" + suffix)
        shutil.copy2(source, normalized)
    destination = directory / "converted.pdf"
    errors = []
    if os.name == "nt":
        progress("正在调用 PowerPoint 转为 PDF…")
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--powerpoint", str(normalized), str(destination)]
        else:
            launcher = Path(__file__).with_name("watermark_gui.py")
            command = [sys.executable, str(launcher), "--powerpoint", str(normalized), str(destination)]
        try:
            run_converter(command, cancel, office=True)
            if not destination.is_file():
                raise RuntimeError("PowerPoint 未生成 PDF 文件。")
            return destination
        except Cancelled:
            raise
        except Exception as error:
            detail_file = Path(str(destination) + ".error.txt")
            detail = detail_file.read_text(encoding="utf-8") if detail_file.is_file() else str(error)
            errors.append("PowerPoint: " + detail)
    office = find_libreoffice()
    if office:
        progress("正在调用 LibreOffice 转为 PDF…")
        output_directory = directory / "libreoffice_output"
        output_directory.mkdir()
        profile = (directory / "libreoffice_profile").resolve().as_uri()
        try:
            run_converter([office, "-env:UserInstallation=" + profile,
                           "--headless", "--convert-to", "pdf:impress_pdf_Export",
                           "--outdir", str(output_directory), str(normalized)], cancel)
            result = output_directory / (normalized.stem + ".pdf")
            if not result.is_file():
                raise RuntimeError("LibreOffice 未生成 PDF 文件。")
            result.replace(destination)
            return destination
        except Cancelled:
            raise
        except Exception as error:
            errors.append("LibreOffice: " + str(error))
    explanation = "PPT 转 PDF 需要本机安装 Microsoft PowerPoint 或 LibreOffice。\n" \
                  "已安装 PowerPoint 时，请确认它能正常打开此文件。\n" \
                  "仅处理 PDF 文件不需要安装办公软件。"
    if errors:
        explanation += "\n\n转换详情：\n" + "\n".join(errors)
    raise RuntimeError(explanation)


def prepare_document(source: str, cache: str, password: str = "",
                     cancel: threading.Event | None = None,
                     progress: Callable[[str], None] = lambda _: None) -> DocumentInfo:
    original = Path(source).resolve()
    kind = detect_kind(original)
    if kind in IMAGE_KINDS:
        return prepare_image_document(original, kind, cache, cancel, progress)
    pdf = original
    if kind != "PDF":
        directory = Path(cache) / uuid.uuid4().hex
        directory.mkdir(parents=True)
        pdf = convert_presentation(original, kind, directory, cancel, progress)
    check_cancel(cancel)
    with open_pdf(str(pdf), password) as document:
        if document.needs_pass and not (document.permissions & fitz.PDF_PERM_MODIFY):
            if not (document.authenticate(password) & 4):
                raise ValueError("PDF 限制了修改权限，请提供具有修改权限的文件或所有者密码。")
        return DocumentInfo(str(original), str(pdf), kind, len(document), password)


def prepare_image_document(source: Path, kind: str, cache: str,
                           cancel: threading.Event | None = None,
                           progress: Callable[[str], None] = lambda _: None) -> DocumentInfo:
    """Reuse PDF editing coordinates while retaining original image pixels for export."""
    directory = Path(cache) / uuid.uuid4().hex
    directory.mkdir(parents=True)
    pdf = directory / "image_preview.pdf"
    assets = []
    with Image.open(source) as original, fitz.open() as document:
        frames = getattr(original, "n_frames", 1)
        for index in range(frames):
            check_cancel(cancel)
            progress(f"{source.name}：正在读取图片第 {index + 1} / {frames} 帧")
            original.seek(index)
            with ImageOps.exif_transpose(original) as oriented:
                image = oriented.convert("RGBA")
                try:
                    asset = directory / f"image_{index + 1:04d}.png"
                    options = {}
                    if oriented.mode != "CMYK" and oriented.info.get("icc_profile"):
                        options["icc_profile"] = oriented.info["icc_profile"]
                    image.save(asset, "PNG", **options)
                    assets.append(str(asset))
                    # Consistent editing scale for high-resolution photos; export
                    # below still uses every original pixel, without downsampling.
                    scale = max(16 / min(image.size), min(.75, 960 / max(image.size)))
                    width, height = image.width * scale, image.height * scale
                    page = document.new_page(width=width, height=height)
                    page.insert_image(page.rect, filename=str(asset), keep_proportion=False)
                finally:
                    image.close()
        check_cancel(cancel)
        document.save(pdf, deflate=True)
    return DocumentInfo(str(source), str(pdf), kind, len(assets), image_pages=tuple(assets))


class WatermarkPainter:
    """Reuse one high-resolution transparent asset across all PDF pages."""
    SCALE = 3

    def __init__(self, settings: WatermarkSettings):
        self.settings = settings
        self.asset: Image.Image | None = None
        self.stream = b""
        self.xref = 0
        if settings.mode == "none":
            return
        if settings.mode not in ("text", "image"):
            raise ValueError("水印类型无效。")
        if not 1 <= settings.opacity <= 100:
            raise ValueError("透明度必须为 1–100%。")
        if settings.margin < 0 or settings.gap < 0:
            raise ValueError("页边距和间距不能为负数。")
        if settings.mode == "text":
            text = settings.text.strip()
            if not text:
                raise ValueError("请先输入水印文字。")
            if len(text) > 2000:
                raise ValueError("水印文字过长，请控制在 2000 字以内。")
            if not 8 <= settings.font_size <= 200:
                raise ValueError("字号必须为 8–200 pt。")
            fonts = font_choices()
            font_path = settings.font_path or (fonts[0][1] if fonts else "")
            if not Path(font_path).is_file():
                raise ValueError("没有找到字体。请通过“选择字体文件”指定 .ttf 或 .ttc 字体。")
            font = ImageFont.truetype(font_path, settings.font_size * self.SCALE)
            spacing = max(3, settings.font_size * self.SCALE // 5)
            probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
            box = probe.multiline_textbbox((0, 0), text, font=font, spacing=spacing, align="center")
            width, height = math.ceil(box[2] - box[0]) + 12, math.ceil(box[3] - box[1]) + 12
            if width * height > 24_000_000:
                raise ValueError("水印文字尺寸过大，请减少文字或字号。")
            asset = Image.new("RGBA", (max(1, width), max(1, height)))
            color = ImageColor.getrgb(settings.color)
            ImageDraw.Draw(asset).multiline_text((6 - box[0], 6 - box[1]), text,
                font=font, fill=color + (255,), spacing=spacing, align="center")
        else:
            if not Path(settings.image_path).is_file():
                raise ValueError("请先选择水印图片。")
            if not 1 <= settings.image_width <= 100:
                raise ValueError("图片宽度必须为页面宽度的 1–100%。")
            with Image.open(settings.image_path) as original:
                asset = ImageOps.exif_transpose(original).convert("RGBA")
            # Keep memory bounded while retaining sufficient print resolution.
            asset.thumbnail((3600, 3600), Image.Resampling.LANCZOS)
            if settings.image_tint:
                colored = Image.new("RGBA", asset.size, ImageColor.getrgb(settings.color) + (0,))
                colored.putalpha(asset.getchannel("A"))
                asset = colored
        alpha = asset.getchannel("A").point(lambda value: round(value * settings.opacity / 100))
        asset.putalpha(alpha)
        self.unrotated_size = asset.size
        if settings.angle % 360:
            asset = asset.rotate(-settings.angle, resample=Image.Resampling.BICUBIC, expand=True)
        self.asset = asset
        with io.BytesIO() as buffer:
            asset.save(buffer, format="PNG")
            self.stream = buffer.getvalue()

    def apply(self, page: fitz.Page, page_index: int = 0) -> None:
        if self.asset is None:
            return
        settings = self.settings
        width, height = page.rect.width, page.rect.height
        margin = min(float(settings.margin), width / 4, height / 4)
        if settings.mode == "text":
            mark_width = self.asset.width / self.SCALE
            mark_height = self.asset.height / self.SCALE
        else:
            scale = width * settings.image_width / 100 / self.unrotated_size[0]
            mark_width, mark_height = self.asset.width * scale, self.asset.height * scale
        scale = min(1.0, (width - 2 * margin) / mark_width, (height - 2 * margin) / mark_height)
        mark_width, mark_height = mark_width * scale, mark_height * scale
        if settings.tiled:
            columns = max(1, math.floor((width - 2 * margin + settings.gap) / (mark_width + settings.gap)))
            rows = max(1, math.floor((height - 2 * margin + settings.gap) / (mark_height + settings.gap)))
            if columns * rows > 4000:
                raise ValueError("平铺水印过密，请增大字号或间距。")
            start_x = (width - columns * mark_width - (columns - 1) * settings.gap) / 2
            start_y = (height - rows * mark_height - (rows - 1) * settings.gap) / 2
            positions = ((start_x + column * (mark_width + settings.gap),
                          start_y + row * (mark_height + settings.gap))
                         for row in range(rows) for column in range(columns))
        else:
            anchors = {"top_left": (0, 0), "top": (0.5, 0), "top_right": (1, 0),
                       "left": (0, 0.5), "center": (0.5, 0.5), "right": (1, 0.5),
                       "bottom_left": (0, 1), "bottom": (0.5, 1), "bottom_right": (1, 1)}
            if settings.position not in anchors:
                raise ValueError("水印位置无效。")
            horizontal, vertical = anchors[settings.position]
            positions = [(margin + (width - 2 * margin - mark_width) * horizontal,
                          margin + (height - 2 * margin - mark_height) * vertical)]
        for left, top in positions:
            rect = fitz.Rect(left, top, left + mark_width, top + mark_height)
            # Work in displayed-page coordinates, then compensate PDF page rotation.
            target = rect * page.derotation_matrix
            self.xref = page.insert_image(target, stream=self.stream if not self.xref else None,
                xref=self.xref, overlay=True, keep_proportion=True, rotate=page.rotation)


def render_preview(info: DocumentInfo, page_number: int, settings: WatermarkSettings,
                   max_width: int = 1450, max_height: int = 1100,
                   cancel: threading.Event | None = None) -> bytes:
    check_cancel(cancel)
    painter = make_painter(settings)
    with open_pdf(info.pdf, info.password) as document:
        page = document[page_number]
        painter.apply(page, page_number)
        scale = min(max_width / page.rect.width, max_height / page.rect.height, 2.0)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        check_cancel(cancel)
        return pixmap.tobytes("png")


def same_path(first: str | Path, second: str | Path) -> bool:
    a, b = Path(first), Path(second)
    if os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve())):
        return True
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def export_target(info: DocumentInfo, destination: str, extensions: tuple[str, ...]) -> Path:
    target = Path(destination).resolve()
    if target.suffix.lower() not in extensions:
        raise ValueError("输出文件扩展名必须为 " + " / ".join(extensions) + "。")
    if any(same_path(target, path) for path in (info.source, info.pdf, *info.image_pages)):
        raise ValueError("请选择新的输出文件名，不能覆盖原文件。")
    if not target.parent.is_dir():
        raise ValueError("输出文件夹不存在。")
    return target


def export_pdf(info: DocumentInfo, destination: str, settings: WatermarkSettings | WatermarkStyle,
               cancel: threading.Event | None = None,
               progress: Callable[[str], None] = lambda _: None) -> str:
    target = export_target(info, destination, (".pdf",))
    check_cancel(cancel)
    painter = make_painter(settings)
    descriptor, temporary = tempfile.mkstemp(prefix=".watermark_", suffix=".pdf", dir=str(target.parent))
    os.close(descriptor)
    try:
        with open_pdf(info.pdf, info.password) as document:
            for index, page in enumerate(document):
                check_cancel(cancel)
                painter.apply(page, index)
                progress(f"{Path(info.source).name}：正在处理第 {index + 1} / {len(document)} 页")
            check_cancel(cancel)
            # Keep vectors, selectable source text, annotations and document structure.
            document.save(temporary, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        check_cancel(cancel)
        with open_pdf(temporary, info.password) as verification:
            if len(verification) != info.pages:
                raise RuntimeError("导出页数校验失败。")
        check_cancel(cancel)
        os.replace(temporary, target)
        return str(target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def render_image_page(info: DocumentInfo, page_number: int, style: WatermarkStyle,
                      cancel: threading.Event | None = None, dpi: int = 150) -> Image.Image:
    check_cancel(cancel)
    if not 0 <= page_number < info.pages:
        raise ValueError("导出页码超出文件范围。")
    if not info.image_pages:
        # PDF / PowerPoint pages are rasterized only when exporting images.
        with open_pdf(info.pdf, info.password) as document:
            page = document[page_number]
            make_painter(style).apply(page, page_number)
            pixmap = page.get_pixmap(dpi=dpi, alpha=False)
            check_cancel(cancel)
            return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    with Image.open(info.image_pages[page_number]) as source:
        image = source.convert("RGBA")
    try:
        with open_pdf(info.pdf) as document:
            width, height = document[page_number].rect.width, document[page_number].rect.height
        for layer in style.layers:
            check_cancel(cancel)
            if layer.page_index is not None and layer.page_index != page_number:
                continue
            composite_layer(image, layer, width, height, cancel)
        return image
    except Exception:
        image.close()
        raise


def export_image(info: DocumentInfo, page_number: int, destination: str, style: WatermarkStyle,
                 cancel: threading.Event | None = None,
                 progress: Callable[[str], None] = lambda _: None) -> str:
    target = export_target(info, destination, (".png", ".jpg", ".jpeg", ".webp"))
    check_cancel(cancel)
    progress(f"{Path(info.source).name}：正在导出第 {page_number + 1} / {info.pages} 页图片")
    image = render_image_page(info, page_number, style, cancel)
    try:
        descriptor, temporary = tempfile.mkstemp(prefix=".watermark_", suffix=target.suffix, dir=target.parent)
    except Exception:
        image.close()
        raise
    os.close(descriptor)
    try:
        extension = target.suffix.lower()
        options = {"icc_profile": image.info["icc_profile"]} if image.info.get("icc_profile") else {}
        if extension in (".jpg", ".jpeg"):
            with Image.new("RGB", image.size, "white") as white:
                if image.mode == "RGBA":
                    white.paste(image, mask=image.getchannel("A"))
                else:
                    white.paste(image)
                white.save(temporary, "JPEG", quality=95, subsampling=0, **options)
        else:
            if extension == ".webp":
                options["lossless"] = True
            image.save(temporary, "PNG" if extension == ".png" else "WEBP", **options)
        check_cancel(cancel)
        with Image.open(temporary) as verification:
            if verification.size != image.size:
                raise RuntimeError("导出图片尺寸校验失败。")
            verification.verify()
        check_cancel(cancel)
        os.replace(temporary, target)
        return str(target)
    finally:
        image.close()
        if os.path.exists(temporary):
            os.unlink(temporary)


def unused_destination(folder: str, stem: str, reserved: set[str] | None = None,
                       extension: str = ".pdf") -> str:
    reserved = reserved if reserved is not None else set()
    candidate = Path(folder) / (stem + extension)
    number = 2
    while candidate.exists() or os.path.normcase(str(candidate.resolve())) in reserved:
        candidate = Path(folder) / f"{stem}_{number}{extension}"
        number += 1
    reserved.add(os.path.normcase(str(candidate.resolve())))
    return str(candidate)


def document_page_sizes(info: DocumentInfo, cancel: threading.Event | None = None) -> list[tuple[float, float]]:
    """Read visible dimensions without rasterizing the whole document."""
    sizes = []
    with open_pdf(info.pdf, info.password) as document:
        for page in document:
            check_cancel(cancel)
            sizes.append((page.rect.width, page.rect.height))
    return sizes


def render_background(info: DocumentInfo, page_number: int,
                      cancel: threading.Event | None = None) -> dict:
    check_cancel(cancel)
    with open_pdf(info.pdf, info.password) as document:
        page = document[page_number]
        scale = min(1500 / page.rect.width, 1200 / page.rect.height, 2.0)
        png = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
        check_cancel(cancel)
        return {"png": png, "width": page.rect.width, "height": page.rect.height}
