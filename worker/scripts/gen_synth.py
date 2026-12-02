"""Generate a synthetic dataset.

Usage: uv run python scripts/gen_synth.py data/datasets/synth-v1 --n-base 6 --seed 1234
       [--kinds lowres,blur] [--levels 1,2,3] [--overlay]  (overlay draws GT boxes for QA)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from ocr_worker.synth import KINDS, generate


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--n-base", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--kinds", default=",".join(KINDS))
    ap.add_argument("--levels", default="1,2,3")
    ap.add_argument("--overlay", action="store_true")
    a = ap.parse_args()
    mf = generate(
        a.out,
        n_base=a.n_base,
        kinds=a.kinds.split(","),
        levels=tuple(int(x) for x in a.levels.split(",")),
        seed=a.seed,
    )
    rows = [json.loads(x) for x in mf.read_text().splitlines()]
    print(f"{len(rows)} pages -> {mf}")
    if a.overlay:
        od = a.out / "overlay"
        od.mkdir(exist_ok=True)
        for row in rows:
            im = Image.open(a.out / "images" / f"{row['id']}.png").convert("RGB")
            d = ImageDraw.Draw(im)
            for ln in row["lines"]:
                d.rectangle(ln["bbox"], outline=(0, 160, 255), width=2)
            im.save(od / f"{row['id']}.png")


if __name__ == "__main__":
    main()
