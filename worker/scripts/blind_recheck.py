"""Estimate how often the person-made GT is wrong: re-enter a random sample of fields blind.

The ○ fields' GT is a VLM trial read the person confirmed while looking at it, so a slip in
confirming hides there. This draws a fixed random sample of those fields and writes a local page
that shows each field's image only (no VLM read, no GT). The person types what they see; the page
downloads the entries as JSON, and `score` compares them with the GT.

  uv run python scripts/blind_recheck.py make  --dataset tax-slips-v1 --n 20 --out <dir>
  uv run python scripts/blind_recheck.py score --dataset tax-slips-v1 --sample <dir>/sample.json --entries <entries.json>

The page holds images of the forms: keep it local, never publish it.
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw

from ocr_worker import store
from ocr_worker.engines.vlm import STAMP_PAD, stamp_bbox
from ocr_worker.fieldeval import load_fields, scored, wilson

KIND_JA = {"amount": "金額", "date": "日付", "code": "番号・コード", "count": "件数", "other": "その他の数値",
           "text": "文字", "choice": "選択（丸囲み）"}
SOURCE_JA = {"printed": "印字", "handwritten": "手書き", "stamp": "スタンプ"}


def field_image(path: str, bbox: list[float], stamp: bool) -> str:
    """The field with some context around it and its box drawn in red, as a data URL."""
    img = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = bbox
    box = stamp_bbox(tuple(bbox), img.width, img.height, STAMP_PAD) if stamp else (x0, y0, x1, y1)
    m = max(24, 0.6 * (box[3] - box[1]))
    cx0, cy0 = max(0, box[0] - m), max(0, box[1] - m)
    crop = img.crop((round(cx0), round(cy0), round(min(img.width, box[2] + m)), round(min(img.height, box[3] + m))))
    k = max(1.0, 160 / crop.height)
    crop = crop.resize((round(crop.width * k), round(crop.height * k)), Image.LANCZOS)
    d = ImageDraw.Draw(crop)
    d.rectangle([(x0 - cx0) * k, (y0 - cy0) * k, (x1 - cx0) * k, (y1 - cy0) * k], outline=(220, 30, 30), width=3)
    buf = io.BytesIO()
    crop.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


PAGE = """<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><title>正解の入力し直し（{n} 欄）</title>
<style>body{{font-family:system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#222}}
.item{{border:1px solid #ccc;border-radius:8px;padding:12px 16px;margin:16px 0}}.meta{{color:#555;font-size:14px;margin-bottom:8px}}
img{{max-width:100%;border:1px solid #eee}}input{{width:100%;font-size:18px;padding:6px;margin-top:8px;box-sizing:border-box}}
button{{font-size:16px;padding:8px 20px;margin:16px 0}}.note{{background:#f6f6f6;padding:12px 16px;border-radius:8px;font-size:14px}}</style></head><body>
<h1>正解の入力し直し（{n} 欄）</h1>
<div class="note">赤い枠の中の値を、画像を見て入力してください。AI の読みや前回の正解は表示していません。<br>
・書かれているとおりに入力（金額の ¥ やカンマ、日付の書き方はそのままで構いません）<br>
・スタンプは行ごとに「 / 」で区切って入力（例: 銀行名 / 支店名 / 5.6.28）<br>
・取り消し線で消された文字は入れない<br>
・選択欄は丸で囲まれた選択肢を入力<br>
入力は自動でこのブラウザに保存されます。最後に「結果を保存」を押すと JSON ファイルがダウンロードされます。</div>
{items}
<button id="save">結果を保存</button>
<script>
const K='blind-recheck-{seed}';const saved=JSON.parse(localStorage.getItem(K)||'{{}}');
document.querySelectorAll('input[data-key]').forEach(el=>{{el.value=saved[el.dataset.key]||'';
el.addEventListener('input',()=>{{saved[el.dataset.key]=el.value;localStorage.setItem(K,JSON.stringify(saved));}});}});
document.getElementById('save').onclick=()=>{{const out={{}};document.querySelectorAll('input[data-key]').forEach(el=>out[el.dataset.key]=el.value);
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{{type:'application/json'}}));
a.download='blind_entries.json';a.click();}};
</script></body></html>"""


def cmd_make(dataset: str, n: int, seed: int, out: Path) -> None:
    fields = [f for f in load_fields(store.connect(), dataset) if f["gt_origin"] == "ok"]
    sample = sorted(random.Random(seed).sample(fields, n), key=lambda f: (f["page_key"], f["key"]))
    out.mkdir(parents=True, exist_ok=True)
    (out / "sample.json").write_text(json.dumps({"dataset": dataset, "seed": seed, "pool": len(fields),
                                                 "keys": [f["key"] for f in sample]}, ensure_ascii=False, indent=1))
    items = []
    for i, f in enumerate(sample, 1):
        opts = f"　選択肢: {html.escape(' / '.join(f['options']))}" if f.get("options") else ""
        items.append(
            f'<div class="item"><div class="meta">{i}. {html.escape(f["name"])}　（{KIND_JA[f["type"]]} · '
            f'{SOURCE_JA[f["source"]]}）{opts}</div><img src="{field_image(f["image_path"], f["bbox"], f["source"] == "stamp")}">'
            f'<input data-key="{f["key"]}" autocomplete="off"></div>'
        )
    (out / "recheck.html").write_text(PAGE.format(n=n, seed=seed, items="\n".join(items)))
    print(f"{n} of {len(fields)} confirmed-read fields → {out / 'recheck.html'}")


def cmd_score(dataset: str, sample_path: Path, entries_path: Path) -> None:
    sample = json.loads(sample_path.read_text())
    entries = json.loads(entries_path.read_text())
    by_key = {f["key"]: f for f in load_fields(store.connect(), dataset)}
    agree = 0
    diffs = []
    for k in sample["keys"]:
        f = by_key[k]
        s = scored(f, entries.get(k, ""))
        agree += s["exact"]
        if not s["exact"]:
            diffs.append((f, entries.get(k, ""), s))
    n = len(sample["keys"])
    lo, hi = wilson(n - agree, n)
    print(f"agree {agree}/{n}; disagree {n - agree} (95% CI of the disagreement rate {100 * lo:.0f}–{100 * hi:.0f}%)")
    for f, e, s in diffs:
        print(f"  {f['key']} {f['page_key']} {f['name']} ({f['type']}/{f['source']}): GT {f['gt']!r}  re-entry {e!r}"
              f"  keys {s['gt_key']!r} vs {s['pred_key']!r}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["make", "score"])
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=75)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--sample", type=Path)
    ap.add_argument("--entries", type=Path)
    a = ap.parse_args()
    if a.cmd == "make":
        cmd_make(a.dataset, a.n, a.seed, a.out)
    else:
        cmd_score(a.dataset, a.sample, a.entries)


if __name__ == "__main__":
    main()
