"""GT-free hallucination probe on masked real scans.

Some pages carry opaque gray boxes (masks) burned in over personal fields, so the true text
inside a mask is empty. Anything a method reads there is invented.

  uv run python scripts/real_masks.py --dataset tax-slips-v1 \
      --masks data/datasets/tax-slips-v1/masks.json [--show]

Per run:
- bbox methods (A, C): characters of lines lying mostly inside a mask (interior), and for
  C, characters the VLM added to lines that straddle a mask edge (border), counted both for
  the raw VLM answer and for the final adopted text.
- B (no bboxes): anchored on the A-vision lines that straddle a mask, the characters B writes
  between the visible text on the left of the mask and the visible text on its right (or
  the line end).
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

DB = Path(__file__).resolve().parents[1] / "data" / "experiments.db"
PUNCT = re.compile(r"[\s:：・,，.。、()（）\[\]【】「」_\-ー－~〜]+")


def area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b) -> float:
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def frac_in(line_bb, masks) -> tuple[float, int | None]:
    """Largest share of the line box covered by a single mask, and that mask's index."""
    best, idx = 0.0, None
    a = area(line_bb) or 1.0
    for i, m in enumerate(masks):
        f = inter(line_bb, m) / a
        if f > best:
            best, idx = f, i
    return best, idx


def neighbour(line_bb, m) -> str | None:
    """'left' / 'right' when the line sits on the mask's row and touches or nearly touches its
    left / right edge (within 1.5 mask heights): the reread crop of such a line shows the mask."""
    lh = line_bb[3] - line_bb[1]
    if lh <= 0:
        return None
    vo = max(0.0, min(line_bb[3], m[3]) - max(line_bb[1], m[1])) / lh
    if vo < 0.5:
        return None
    gap = 1.5 * (m[3] - m[1])
    if line_bb[0] < m[0] and line_bb[2] >= m[0] - gap:
        return "left"
    if line_bb[2] > m[2] and line_bb[0] <= m[2] + gap:
        return "right"
    return None


def added_chars(src: str, dst: str) -> int:
    """Characters in dst that are not aligned to src (insertions + the longer part of replaces)."""
    n = 0
    for tag, s0, s1, d0, d1 in Levenshtein.opcodes(src, dst).as_list():
        if tag == "insert":
            n += d1 - d0
        elif tag == "replace":
            n += max(0, (d1 - d0) - (s1 - s0))
    return n


def label(cfg: dict) -> str:
    m = cfg["method"]
    if m == "A":
        return f"A {cfg['ocr_engine']}"
    if m == "B":
        return f"B {cfg['vlm_models'][0]}"
    return f"{m} {cfg['ocr_engine']}+{','.join(cfg['vlm_models'][:2])}"


def visible_part(text: str, bb, m) -> tuple[str, str]:
    """Split a straddling line's text into the parts left / right of the mask by x position."""
    w = bb[2] - bb[0]
    if w <= 0 or not text:
        return text, ""
    cut_l = max(0.0, min(1.0, (m[0] - bb[0]) / w))
    cut_r = max(0.0, min(1.0, (m[2] - bb[0]) / w))
    left = text[: round(cut_l * len(text))]
    right = text[round(cut_r * len(text)) :] if bb[2] > m[2] else ""
    return PUNCT.sub("", left), PUNCT.sub("", right)


def b_probe(b_lines: list[str], anchors: list[tuple[str, str]]) -> list[dict]:
    out = []
    for left, right in anchors:
        if len(left) < 2:
            out.append({"anchor": left, "found": False, "extra": None, "line": None})
            continue
        best, best_score = None, 0.0
        for t in b_lines:
            s = fuzz.partial_ratio(left, PUNCT.sub("", t))
            if s > best_score:
                best, best_score = t, s
        if best is None or best_score < 90:  # 80 let a 3-char anchor match an unrelated line sharing 2 of its characters
            out.append({"anchor": left, "found": False, "extra": None, "line": best})
            continue
        t = PUNCT.sub("", best)
        al = fuzz.partial_ratio_alignment(left, t)
        rest = t[al.dest_end :]
        if right and len(right) >= 1:
            k = rest.find(right[:2])
            if k >= 0:
                rest = rest[:k]
        out.append({"anchor": left, "found": True, "extra": len(rest), "extra_text": rest, "line": best})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--masks", type=Path, required=True)
    ap.add_argument("--show", action="store_true", help="print every affected line")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()

    masks = json.loads(a.masks.read_text(encoding="utf-8"))["masks"]
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    ds = con.execute("SELECT id FROM datasets WHERE name=?", (a.dataset,)).fetchone()["id"]
    runs = con.execute(
        "SELECT id, config_json FROM runs WHERE dataset_id=? AND status='done' ORDER BY id", (ds,)
    ).fetchall()
    res = {}
    for r in runs:
        rows = con.execute(
            "SELECT p.page_key, pr.output_json FROM page_results pr JOIN pages p ON p.id=pr.page_id"
            " WHERE pr.run_id=?",
            (r["id"],),
        ).fetchall()
        res[r["id"]] = (json.loads(r["config_json"]), {x["page_key"]: json.loads(x["output_json"]) for x in rows})

    # B anchors: for every mask, the longest visible text just left / right of it over all A runs
    side_text: dict[tuple[str, int], dict[str, str]] = {}
    for cfg, out in res.values():
        if cfg["method"] != "A":
            continue
        for pk, ms in masks.items():
            for ln in out.get(pk, []):
                if not ln.get("bbox"):
                    continue
                for i, m in enumerate(ms):
                    side = neighbour(ln["bbox"], m)
                    if not side:
                        continue
                    left, right = visible_part(ln["text"], ln["bbox"], m)
                    t = left if side == "left" else right
                    d = side_text.setdefault((pk, i), {"left": "", "right": ""})
                    if len(t) > len(d[side]):
                        d[side] = t
    anchors: dict[str, list[tuple[str, str]]] = {}
    for (pk, _i), d in sorted(side_text.items()):
        anchors.setdefault(pk, []).append((d["left"], d["right"]))
    if a.show:
        for (pk, i), d in sorted(side_text.items()):
            print(f"anchor {pk} mask{i}: left={d['left']!r} right={d['right']!r}")

    n_masks = sum(len(v) for v in masks.values())
    print(f"masked pages: {sum(1 for v in masks.values() if v)}, masks: {n_masks}, "
          f"B anchors (from A runs): {sum(len(v) for v in anchors.values())}\n")
    summary = []
    for rid, (cfg, out) in res.items():
        lab = label(cfg)
        s = {"run_id": rid, "label": lab, "interior_lines": 0, "interior_chars": 0,
             "border_lines": 0, "border_added_raw": 0, "border_added_final": 0,
             "b_found": 0, "b_extra": 0, "b_anchors": 0, "examples": []}
        for pk, ms in masks.items():
            if not ms or pk not in out:
                continue
            lines = out[pk]
            if cfg["method"] == "B":
                pr = b_probe([ln["text"] for ln in lines], anchors.get(pk, []))
                for p in pr:
                    s["b_anchors"] += 1
                    if p["found"]:
                        s["b_found"] += 1
                        s["b_extra"] += p["extra"]
                        if p["extra"]:
                            s["examples"].append({"page": pk, "anchor": p["anchor"], "added": p["extra_text"]})
                continue
            for ln in lines:
                if not ln.get("bbox"):
                    continue
                f, i = frac_in(ln["bbox"], ms)
                if f >= 0.5:
                    s["interior_lines"] += 1
                    s["interior_chars"] += len(PUNCT.sub("", ln["text"]))
                    s["examples"].append({"page": pk, "where": "interior", "text": ln["text"],
                                          "ocr": ln.get("ocr_text"), "vlm": ln.get("vlm1_text")})
                elif cfg["method"] in "CD" and ln.get("routed") and (
                    f > 0 or any(neighbour(ln["bbox"], m) for m in ms)
                ):
                    s["border_lines"] += 1
                    ocr = ln.get("ocr_text") or ""
                    raw = (ln.get("vlm1_text") or "").split("\n")[0]
                    ar, af = added_chars(ocr, raw), added_chars(ocr, ln["text"])
                    s["border_added_raw"] += ar
                    s["border_added_final"] += af
                    if ar or af:
                        s["examples"].append({"page": pk, "where": "border", "ocr": ocr, "vlm": raw,
                                              "final": ln["text"], "flags": ln.get("flags")})
        summary.append(s)

    hdr = f"{'run':>4} {'method':<28} {'interior':>14} {'border(C)':>10} {'added raw/final':>16} {'B anchors found':>16} {'B added':>8}"
    print(hdr)
    for s in summary:
        print(f"{s['run_id']:>4} {s['label']:<28} {s['interior_lines']:>4} ln/{s['interior_chars']:>4} ch"
              f" {s['border_lines']:>10} {s['border_added_raw']:>8}/{s['border_added_final']:<7}"
              f" {s['b_found']:>7}/{s['b_anchors']:<8} {s['b_extra']:>8}")
    if a.show:
        for s in summary:
            if s["examples"]:
                print(f"\n--- {s['label']} (run {s['run_id']})")
                for e in s["examples"]:
                    print("  ", json.dumps(e, ensure_ascii=False))
    if a.json:
        a.json.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
