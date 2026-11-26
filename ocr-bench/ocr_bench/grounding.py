"""Parse DeepSeek-OCR grounding markup out of the model's text.

Grounded replies interleave content with reference+detection tags:

    <|ref|>Total Due<|/ref|><|det|>[[123, 456, 789, 512]]<|/det|>

Coordinates are integers normalized to a 0–999 grid over the image the model saw.
One `<|det|>` may hold several boxes: `[[x1,y1,x2,y2],[x1,y1,x2,y2]]`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# <|ref|>LABEL<|/ref|><|det|>[[...],[...]]<|/det|>
_REF_DET = re.compile(
    r"<\|ref\|>(?P<label>.*?)<\|/ref\|>\s*<\|det\|>(?P<dets>.*?)<\|/det\|>",
    re.DOTALL,
)
_BOX = re.compile(r"\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]")
# Any leftover grounding tokens, for cleaning text down to plain content.
_ANY_TAG = re.compile(r"<\|/?(?:ref|det|grounding)\|>")
_DET_BLOCK = re.compile(r"<\|det\|>.*?<\|/det\|>", re.DOTALL)

_GRID = 999.0  # coordinate normalization range


@dataclass
class Region:
    label: str
    # boxes in absolute pixels of the passed image: (x1, y1, x2, y2)
    boxes: list[tuple[int, int, int, int]]


def parse_grounding(text: str, width: int, height: int) -> list[Region]:
    """Extract labelled regions, scaling normalized coords to pixels of a W×H image."""
    regions: list[Region] = []
    for m in _REF_DET.finditer(text):
        boxes = []
        for bx in _BOX.finditer(m.group("dets")):
            x1, y1, x2, y2 = (int(v) for v in bx.groups())
            px = (
                round(x1 / _GRID * width),
                round(y1 / _GRID * height),
                round(x2 / _GRID * width),
                round(y2 / _GRID * height),
            )
            # normalize ordering so x1<=x2, y1<=y2
            boxes.append((min(px[0], px[2]), min(px[1], px[3]), max(px[0], px[2]), max(px[1], px[3])))
        if boxes:
            regions.append(Region(label=m.group("label").strip(), boxes=boxes))
    return regions


def strip_grounding(text: str) -> str:
    """Drop grounding markup, leaving readable content (e.g. markdown).

    A `<|ref|>LABEL<|/ref|><|det|>…<|/det|>` pair goes as a whole: in DeepSeek's grounded
    markdown the label is the block's category ("text", "title", "image"), not page
    content, so keeping it would put a stray word before every block.
    """
    text = _REF_DET.sub("", text)
    text = _DET_BLOCK.sub("", text)
    text = _ANY_TAG.sub("", text)
    return text.strip()
