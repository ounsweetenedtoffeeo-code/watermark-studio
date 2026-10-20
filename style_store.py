"""Named local watermark styles, with copied image assets and atomic JSON saves."""
from __future__ import annotations
import copy
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import asdict, fields
from pathlib import Path

from watermark_engine import WatermarkLayer, WatermarkStyle, font_choices, layer_painter


class StyleStore:
    def __init__(self, directory: str | Path | None = None):
        if directory is None:
            directory = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "PPTPDFWatermark"
        self.directory = Path(directory)
        self.path = self.directory / "styles.json"
        self.styles: dict[str, WatermarkStyle] = {}
        self.default = "默认样式"
        self.load_error = ""
        self.load()

    def load(self):
        self.styles = {"默认样式": WatermarkStyle()}
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            valid_fields = {field.name for field in fields(WatermarkLayer)}
            for name, payload in data.get("styles", {}).items():
                layers = []
                for value in payload.get("layers", []):
                    layer = WatermarkLayer(**{key: item for key, item in value.items() if key in valid_fields})
                    if layer.font_path and not Path(layer.font_path).is_file():
                        choices = font_choices()
                        layer.font_path = choices[0][1] if choices else ""
                    layers.append(layer)
                self.styles[name] = WatermarkStyle(name=name, layers=layers)
            requested = data.get("default", "默认样式")
            self.default = requested if requested in self.styles else "默认样式"
        except (OSError, ValueError, TypeError, KeyError) as error:
            self.load_error = "样式配置未能读取，已加载默认样式：" + str(error)

    def current(self) -> WatermarkStyle:
        return copy.deepcopy(self.styles[self.default])

    def save(self, name: str, style: WatermarkStyle) -> WatermarkStyle:
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("样式名称请使用 1–80 个字符。")
        saved = copy.deepcopy(style)
        saved.name = name
        assets = self.directory / "assets"
        for layer in saved.layers:
            layer_painter(layer)  # Validate before making this the startup default.
            if layer.mode == "image":
                source = Path(layer.image_path)
                if not source.is_file():
                    raise ValueError("样式中的水印图片不存在，请重新选择图片。")
                content = source.read_bytes()
                assets.mkdir(parents=True, exist_ok=True)
                target = assets / (hashlib.sha256(content).hexdigest() + source.suffix.lower())
                if not target.exists():
                    shutil.copy2(source, target)
                layer.image_path = str(target.resolve())
        old_styles, old_default = copy.deepcopy(self.styles), self.default
        self.styles[name] = saved
        self.default = name
        try:
            self.write()
        except Exception:
            self.styles, self.default = old_styles, old_default
            raise
        return copy.deepcopy(saved)

    def select(self, name: str) -> WatermarkStyle:
        if name not in self.styles:
            raise ValueError("样式不存在。")
        previous = self.default
        self.default = name
        try:
            self.write()
        except Exception:
            self.default = previous
            raise
        return copy.deepcopy(self.styles[name])

    def write(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".styles_", suffix=".json", dir=self.directory)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"version": 2, "default": self.default,
                    "styles": {name: asdict(style) for name, style in self.styles.items()}},
                    stream, ensure_ascii=False, indent=2, allow_nan=False)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
