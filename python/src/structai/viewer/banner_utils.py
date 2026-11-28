"""CJK font discovery and Pillow banner overlay utilities for StructAI viewer exports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from structai.viewer.state import resolve_background_color

_CJK_FONT_CANDIDATES: tuple[str, ...] = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)


def find_cjk_font_path() -> Path | None:
    """Locate an installed TrueType/OpenType font with CJK glyph support."""
    for raw_path in _CJK_FONT_CANDIDATES:
        candidate = Path(raw_path)
        if candidate.is_file():
            return candidate
    return None


def _load_font(font_path: Path | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path is not None:
        try:
            return ImageFont.truetype(str(font_path), size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _background_rgb(background_color: str) -> tuple[int, int, int]:
    """Resolve a background colour string into an RGB triple."""
    hex_value = resolve_background_color(background_color).lstrip("#")
    if len(hex_value) == 3:
        hex_value = "".join(ch * 2 for ch in hex_value)
    try:
        return (int(hex_value[0:2], 16), int(hex_value[2:4], 16), int(hex_value[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def overlay_chinese_banner(
    image: np.ndarray,
    title: str = "",
    subtitle: str = "",
    footer: str = "",
    *,
    light_theme: bool = False,
) -> np.ndarray:
    """Draw semi-transparent header/footer strips with CJK/ASCII text via Pillow."""
    arr = np.asarray(image)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f"Expected HxWx3 or HxWx4 image array, got shape {arr.shape}")

    has_alpha = arr.shape[2] == 4
    arr_u8 = arr.astype(np.uint8, copy=False)
    if not (title or subtitle or footer):
        return arr_u8.copy()

    base = Image.fromarray(arr_u8, mode="RGBA" if has_alpha else "RGB").convert("RGBA")
    width, height = base.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_path = find_cjk_font_path()
    title_size = max(18, min(32, height // 30))
    sub_size = max(13, min(22, height // 44))
    footer_size = max(12, min(18, height // 50))

    title_font = _load_font(font_path, title_size)
    sub_font = _load_font(font_path, sub_size)
    footer_font = _load_font(font_path, footer_size)

    pad_x = max(16, width // 64)
    pad_y = max(10, height // 80)

    if light_theme:
        strip_fill = (248, 250, 252, 232)
        accent_line = (2, 132, 199, 220)
        title_color = (15, 23, 42, 255)
        sub_color = (71, 85, 105, 255)
        footer_border = (148, 163, 184, 210)
        footer_color = (30, 41, 59, 255)
    else:
        strip_fill = (15, 23, 42, 210)
        accent_line = (56, 189, 248, 220)
        title_color = (248, 250, 252, 255)
        sub_color = (203, 213, 225, 255)
        footer_border = (100, 116, 139, 200)
        footer_color = (226, 232, 240, 255)

    if title or subtitle:
        lines: list[tuple[str, Any, tuple[int, int, int, int], int]] = []
        total_h = pad_y * 2
        if title:
            bbox = draw.textbbox((0, 0), title, font=title_font)
            th = max(title_size, bbox[3] - bbox[1])
            lines.append((title, title_font, title_color, th))
            total_h += th
        if subtitle:
            bbox = draw.textbbox((0, 0), subtitle, font=sub_font)
            sh = max(sub_size, bbox[3] - bbox[1])
            if lines:
                total_h += 4
            lines.append((subtitle, sub_font, sub_color, sh))
            total_h += sh

        draw.rectangle([(0, 0), (width, total_h)], fill=strip_fill)
        draw.line([(0, total_h), (width, total_h)], fill=accent_line, width=2)

        y_cursor = pad_y
        for idx, (text, font, color, line_h) in enumerate(lines):
            draw.text((pad_x, y_cursor), text, font=font, fill=color)
            y_cursor += line_h + (4 if idx == 0 and len(lines) > 1 else 0)

    if footer:
        bbox = draw.textbbox((0, 0), footer, font=footer_font)
        fh = max(footer_size, bbox[3] - bbox[1])
        strip_h = fh + pad_y * 2
        y_top = max(0, height - strip_h)
        draw.rectangle([(0, y_top), (width, height)], fill=strip_fill)
        draw.line([(0, y_top), (width, y_top)], fill=footer_border, width=1)
        draw.text((pad_x, y_top + pad_y), footer, font=footer_font, fill=footer_color)

    composited = Image.alpha_composite(base, overlay)
    if not has_alpha:
        composited = composited.convert("RGB")
    return np.asarray(composited, dtype=np.uint8)


__all__ = [
    "find_cjk_font_path",
    "overlay_chinese_banner",
]
