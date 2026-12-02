"""Render one clean Japanese invoice-like page with known ground truth (smoke test only)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"
LINES = [
    "請求書",
    "株式会社サンプル商事 御中",
    "請求日: 2026年11月30日",
    "登録番号: T1234567890123",
    "品名: ステンレスボルト M8×25",
    "数量: 1,200個  単価: ¥18",
    "小計: ¥21,600",
    "消費税(10%): ¥2,160",
    "合計金額: ¥23,760-",
    "注記: 図面No.A-1029 R2 参照のこと",
]


def main(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1240, 900), "white")
    d = ImageDraw.Draw(img)
    gt = []
    y = 50
    for i, text in enumerate(LINES):
        size = 44 if i == 0 else 30
        font = ImageFont.truetype(FONT, size)
        x = 80
        d.text((x, y), text, font=font, fill="black")
        x0, y0, x1, y1 = d.textbbox((x, y), text, font=font)
        gt.append({"text": text, "bbox": [x0, y0, x1, y1]})
        y += size + 40
    img.save(out_dir / "smoke.png")
    (out_dir / "smoke.gt.json").write_text(
        json.dumps({"lines": gt}, ensure_ascii=False, indent=1)
    )
    print(out_dir / "smoke.png")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data/smoke"))
