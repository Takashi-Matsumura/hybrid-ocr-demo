"""Synthetic dataset generator.

Layout: <out>/<name>/images/<page_id>.png and <out>/<name>/manifest.jsonl, one
JSON object per page:
  {id, base_id, doc_type, kind, level, params, width, height,
   lines: [{text, bbox, fields}], fields: {name: value}}
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from .content import GENERATORS
from .render import LEVELS, degrade, render

KINDS = list(LEVELS)


def generate(
    out_dir: Path,
    n_base: int = 6,
    kinds: list[str] | None = None,
    levels: tuple[int, ...] = (1, 2, 3),
    seed: int = 1234,
) -> Path:
    kinds = kinds or KINDS
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    doc_types = list(GENERATORS)
    rows = []
    for b in range(n_base):
        r = random.Random(seed * 1000 + b)
        doc_type = doc_types[b % len(doc_types)]
        doc = GENERATORS[doc_type](r)
        base_img, base_gts = render(doc, r)
        variants = [("clean", 0)] + [(k, lv) for k in kinds for lv in levels]
        for kind, lv in variants:
            vr = random.Random(f"{seed}-{b}-{kind}-{lv}")
            img, gts, params = degrade(base_img, base_gts, kind, lv, vr)
            pid = f"b{b:03d}_{kind}{lv}"
            img.save(out_dir / "images" / f"{pid}.png")
            fields: dict[str, str] = {}
            for g in gts:
                fields.update(g.fields)
            rows.append(
                {
                    "id": pid,
                    "base_id": f"b{b:03d}",
                    "doc_type": doc_type,
                    "kind": kind,
                    "level": lv,
                    "params": params,
                    "width": img.width,
                    "height": img.height,
                    "lines": [
                        {
                            "text": g.text,
                            "bbox": [round(v, 1) for v in g.bbox],
                            "fields": g.fields,
                        }
                        for g in gts
                    ],
                    "fields": fields,
                }
            )
    mf = out_dir / "manifest.jsonl"
    mf.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
    (out_dir / "dataset.json").write_text(
        json.dumps(
            {
                "name": out_dir.name,
                "seed": seed,
                "n_base": n_base,
                "kinds": kinds,
                "levels": list(levels),
                "pages": len(rows),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return mf
