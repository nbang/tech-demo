"""Draw parsed grounding regions onto the source image."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .grounding import Region

_PALETTE = [
    (239, 68, 68), (59, 130, 246), (16, 185, 129), (245, 158, 11),
    (139, 92, 246), (236, 72, 153), (20, 184, 166), (249, 115, 22),
]


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSans.ttf", "Arial.ttf", "Helvetica.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_regions(image: str | Path | Image.Image, regions: list[Region]) -> Image.Image:
    """Return a copy of the image with each region's boxes + labels drawn on it."""
    img = (image if isinstance(image, Image.Image) else Image.open(image)).convert("RGB")
    draw = ImageDraw.Draw(img)
    font = _font(max(12, img.width // 90))

    for i, region in enumerate(regions):
        color = _PALETTE[i % len(_PALETTE)]
        for (x1, y1, x2, y2) in region.boxes:
            draw.rectangle((x1, y1, x2, y2), outline=color, width=3)
            label = region.label or "?"
            tb = draw.textbbox((0, 0), label, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            ly = max(0, y1 - th - 4)
            draw.rectangle((x1, ly, x1 + tw + 6, ly + th + 4), fill=color)
            draw.text((x1 + 3, ly + 2), label, fill=(255, 255, 255), font=font)
    return img
