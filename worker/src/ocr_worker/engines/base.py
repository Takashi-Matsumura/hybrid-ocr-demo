"""Common engine interface.

Every engine implements ``read(image, region=None) -> ReadResult``.
``confidence`` is ``None`` when the engine does not report one; engines never
invent a confidence value.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Protocol, Self

from PIL import Image

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1 in page pixel coords


@dataclass
class Char:
    text: str
    confidence: float | None
    bbox: BBox | None = None


@dataclass
class Line:
    text: str
    bbox: BBox | None
    confidence: float | None
    chars: list[Char] | None = None


@dataclass
class ReadResult:
    lines: list[Line]
    latency_ms: float
    engine: str
    model: str
    raw: dict | None = field(default=None, repr=False)  # engine-specific extras

    def to_dict(self) -> dict:
        d = asdict(self)
        d["latencyMs"] = d.pop("latency_ms")
        d.pop("raw", None)
        return d


class Engine(Protocol):
    name: str
    model: str

    def read(self, image: Image.Image, region: BBox | None = None) -> ReadResult: ...


def crop_region(
    image: Image.Image, region: BBox | None
) -> tuple[Image.Image, tuple[float, float]]:
    """Crop to region; return the crop and the (dx, dy) offset to map bboxes back."""
    if region is None:
        return image, (0.0, 0.0)
    x0, y0, x1, y1 = (round(v) for v in region)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(image.width, x1), min(image.height, y1)
    return image.crop((x0, y0, x1, y1)), (float(x0), float(y0))


def shift_bbox(b: BBox | None, off: tuple[float, float]) -> BBox | None:
    if b is None:
        return None
    dx, dy = off
    return (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)


class Timer:
    def __enter__(self) -> Self:
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        self.ms = (time.perf_counter() - self.t0) * 1000.0
