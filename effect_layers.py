"""Frosted strips and full-page interference patterns, without model assets."""
from __future__ import annotations
import io
import math
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter

EFFECT_MODES = frozenset({'glass', 'moire'})


def validate_effect(layer):
    limits = {'glass': [('glass_length', 1, 200), ('glass_height', 1, 60),
                        ('glass_radius', 0, 200), ('glass_blur', 0, 50)],
              'moire': [('moire_spread', 0, 100), ('moire_frequency', 4, 320), ('moire_angle', .2, 45),
                        ('moire_difference', 0, 30), ('moire_line_width', 1, 50),
                        ('moire_phase', 0, 100)]}
    if layer.mode not in limits:
        raise ValueError('水印类型无效。')
    if layer.mode == 'moire' and layer.moire_pattern not in ('rings', 'lattice', 'lines'):
        raise ValueError('摩尔纹样式无效。')
    for name, low, high in limits[layer.mode]:
        value = getattr(layer, name)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('水印效果参数超出有效范围。')
    if not 1 <= layer.opacity <= 100 or not math.isfinite(layer.angle):
        raise ValueError('水印透明度或角度无效。')
    ImageColor.getrgb(layer.color)


class EffectPainter:
    def __init__(self, layer):
        validate_effect(layer)
        self.layer = layer
        self.asset = None
        self.stream = b''
        self.xref = 0


def effect_size(layer, page_width, page_height):
    if layer.mode == 'moire':
        return page_width, page_height
    width = page_width * layer.glass_length / 100
    height = page_height * layer.glass_height / 100
    theta = math.radians(layer.angle)
    return (abs(width * math.cos(theta)) + abs(height * math.sin(theta)),
            abs(width * math.sin(theta)) + abs(height * math.cos(theta)))


def png_bytes(image):
    with io.BytesIO() as stream:
        image.save(stream, 'PNG')
        return stream.getvalue()


def glass_background(layer, image, page_width):
    """Blur the underlying composite once; individual strips sample this image."""
    result = image.convert('RGBA').filter(ImageFilter.GaussianBlur(layer.glass_blur * image.width / page_width))
    # The blurred pixels remain visible beneath a pale, colored glass tint.
    color = ImageColor.getrgb(layer.color)
    tint = tuple(round(255 * .85 + channel * .15) for channel in color)
    with Image.new('RGBA', result.size, tint + (255,)) as wash:
        mixed = Image.blend(result, wash, .18)
    result.close()
    return mixed


def glass_asset(layer, blurred, page_width, page_height, cx, cy):
    scale_x, scale_y = blurred.width / page_width, blurred.height / page_height
    width, height = effect_size(layer, page_width, page_height)
    pixel_width, pixel_height = max(1, round(width * scale_x)), max(1, round(height * scale_y))
    if pixel_width * pixel_height > 32_000_000:
        raise ValueError('玻璃长条尺寸过大，请减小长度或高度。')
    factor = 2 if pixel_width * pixel_height < 2_000_000 else 1
    plain_width = max(1, round(page_width * layer.glass_length / 100 * scale_x * factor))
    plain_height = max(1, round(page_height * layer.glass_height / 100 * scale_y * factor))
    mask = Image.new('L', (plain_width, plain_height))
    radius = min(layer.glass_radius * min(scale_x, scale_y) * factor,
                 plain_width / 2, plain_height / 2)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, plain_width - 1, plain_height - 1), radius=radius, fill=255)
    if layer.angle % 360:
        rotated = mask.rotate(-layer.angle, Image.Resampling.BICUBIC, expand=True)
        mask.close()
        mask = rotated
    resized = mask.resize((pixel_width, pixel_height), Image.Resampling.LANCZOS)
    mask.close()
    mask = resized
    left, top = round(cx * scale_x - pixel_width / 2), round(cy * scale_y - pixel_height / 2)
    patch = blurred.crop((left, top, left + pixel_width, top + pixel_height))
    # Preserve the source alpha; rotated corners and rounded ends remain transparent.
    alpha = ImageChops.multiply(mask, patch.getchannel('A'))
    patch.putalpha(alpha.point(lambda value: round(value * layer.opacity / 100)))
    alpha.close()
    mask.close()
    return patch


def moire_asset(layer, size, page_width, page_height):
    """Full-page circular/lattice interference, with a line-grating option."""
    if layer.moire_pattern != 'lines':
        return interference_asset(layer, size, page_width, page_height)
    width, height = size
    factor = 2 if width * height < 4_000_000 else 1
    width, height = width * factor, height * factor
    sx, sy = width / page_width, height / page_height
    spacing = min(page_width, page_height) / layer.moire_frequency
    radius = math.hypot(page_width, page_height) * 1.5
    masks = []
    for index, direction in enumerate((-1, 1)):
        mask = Image.new('L', (width, height))
        draw = ImageDraw.Draw(mask)
        theta = math.radians(layer.angle + direction * layer.moire_angle / 2)
        nx, ny = math.cos(theta), math.sin(theta)
        tx, ty = -ny, nx
        pitch = spacing * (1 + index * layer.moire_difference / 100)
        phase = index * layer.moire_phase / 100 * pitch
        projections = [nx * x + ny * y for x in (0, page_width) for y in (0, page_height)]
        start = math.floor((min(projections) - phase) / pitch) - 1
        end = math.ceil((max(projections) - phase) / pitch) + 1
        line_width = max(1, round(pitch * layer.moire_line_width / 100 * min(sx, sy)))
        for stripe in range(start, end + 1):
            offset = stripe * pitch + phase
            draw.line(((nx * offset - tx * radius) * sx, (ny * offset - ty * radius) * sy,
                       (nx * offset + tx * radius) * sx, (ny * offset + ty * radius) * sy),
                      fill=255, width=line_width)
        masks.append(mask)
    alpha = ImageChops.add(masks[0], masks[1], scale=2)
    for mask in masks:
        mask.close()
    if factor != 1:
        resized = alpha.resize(size, Image.Resampling.LANCZOS)
        alpha.close()
        alpha = resized
    result = Image.new('RGBA', size, ImageColor.getrgb(layer.color) + (0,))
    result.putalpha(alpha.point(lambda value: round(value * layer.opacity / 100)))
    alpha.close()
    return result


def interference_asset(layer, size, page_width, page_height):
    # NumPy is already part of the optional DCT component. Load it only when
    # rendering a curved/lattice effect, keeping plain-editor startup light.
    import numpy as np
    width, height = size
    short = min(page_width, page_height)
    pitch = short / layer.moire_frequency
    duty = layer.moire_line_width / 100
    px = max(page_width / width, page_height / height)
    xs = (np.arange(width, dtype=np.float32)[None, :] + .5) * page_width / width - page_width / 2
    theta = math.radians(layer.angle)
    cosine, sine = math.cos(theta), math.sin(theta)
    alpha = np.empty((height, width), dtype=np.uint8)
    distance = short * layer.moire_spread / 100

    def stripe(phase, period):
        nearest = np.abs((phase + .5) % 1 - .5)
        return np.clip((duty / 2 - nearest) / max(px / period, .0001) + .5, 0, 1)

    # Generate bounded row blocks rather than several photo-sized float arrays.
    for start in range(0, height, 64):
        end = min(start + 64, height)
        ys = (np.arange(start, end, dtype=np.float32)[:, None] + .5) * page_height / height - page_height / 2
        u, v = cosine * xs + sine * ys, -sine * xs + cosine * ys
        phases, carriers = [], []
        if layer.moire_pattern == 'rings':
            # Offset, slightly elliptical concentric fronts, as in security
            # filigrane patterns. These overlap across the entire page.
            for index, sign in enumerate((-1, 1)):
                local_angle = math.radians(sign * layer.moire_angle / 2)
                c, s = math.cos(local_angle), math.sin(local_angle)
                dx = u - sign * distance * .5
                dy = v - sign * distance * .18
                a, b = c * dx + s * dy, -s * dx + c * dy
                stretch = 1.09
                radius = np.sqrt((a / stretch) ** 2 + (b * stretch) ** 2)
                period = pitch * (1 + index * layer.moire_difference / 100)
                phase = radius / period + index * layer.moire_phase / 100
                phases.append(phase)
                carriers.append(stripe(phase, period))
            # Retain fine rings and enhance their slow beat envelope so the
            # interference remains recognisable when the whole page is viewed.
            envelope = .5 + .5 * np.cos(2 * np.pi * (phases[0] - phases[1]))
            ink = (carriers[0] + carriers[1]) * .5 * (.25 + .75 * envelope)
        else:
            ink = np.zeros((end-start, width), dtype=np.float32)
            for direction in (0, 60, 120):
                phases, carriers = [], []
                for index, sign in enumerate((-1, 1)):
                    angle = math.radians(direction + sign * layer.moire_angle / 2)
                    period = pitch * (1 + index * layer.moire_difference / 100)
                    phase = (u * math.cos(angle) + v * math.sin(angle)) / period + index * layer.moire_phase / 100
                    phases.append(phase)
                    carriers.append(stripe(phase, period))
                envelope = .5 + .5 * np.cos(2 * np.pi * (phases[0] - phases[1]))
                ink += (carriers[0] + carriers[1]) * .5 * (.25 + .75 * envelope) / 3
        alpha[start:end] = np.rint(np.clip(ink, 0, 1) * 255 * layer.opacity / 100).astype(np.uint8)
    result = Image.new('RGBA', size, ImageColor.getrgb(layer.color) + (0,))
    mask = Image.fromarray(alpha)
    result.putalpha(mask)
    mask.close()
    return result
