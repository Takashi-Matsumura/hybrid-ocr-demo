"""Random but reproducible Japanese business-document content with field annotations.

Each document is a list of ``(text, fields)`` lines, where ``fields`` maps a field
name (amount/date/reg_no/...) to the exact substring of ``text`` holding its value.
Content deliberately includes OCR-confusable characters (単/单 neighbours, long-vowel
vs hyphen, 0/O, 1/l, ¥/円, ×/x).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

COMPANIES = [
    "株式会社サンプル商事",
    "有限会社北斗精機",
    "東邦テクノロジー株式会社",
    "株式会社ミナト製作所",
    "合同会社オーロラ物産",
    "株式会社三協ロジスティクス",
    "中央電設工業株式会社",
    "株式会社ヤマブキ食品",
]
ITEMS = [
    ("ステンレスボルト M8×25", "個"),
    ("六角ナット M10", "個"),
    ("アルミフレーム 20×20 L=1000", "本"),
    ("ケーブル VVF2.0-3C", "m"),
    ("ベアリング 6204ZZ", "個"),
    ("パッキン NBR-70 Φ32", "枚"),
    ("コピー用紙 A4 500枚", "冊"),
    ("ソフトウェア保守料(年間)", "式"),
    ("シール材 ブチルテープ", "巻"),
    ("ボールペン 0.7mm 黒", "本"),
    ("サーバーラック 42U", "台"),
    ("オイルフィルター OF-120", "個"),
]
NOTES = [
    "表面処理: 三価クロメート",
    "指示なき角部は C0.5 とする",
    "公差は JIS B 0405-m による",
    "材質: SUS304 2B",
    "ねじ部はマスキングのこと",
    "溶接後 歪み取り要",
    "バリ・カエリなきこと",
    "穴位置 ±0.1 以内",
    "塗装色: マンセル N7.5 半艶",
    "熱処理: 焼入焼戻 HRC40~45",
]


@dataclass
class DocLine:
    text: str
    fields: dict[str, str] = field(default_factory=dict)
    size: int = 30
    bold: bool = False
    indent: int = 0


@dataclass
class Document:
    doc_type: str
    lines: list[DocLine]


def _yen(n: int) -> str:
    return f"¥{n:,}"


def _date(r: random.Random) -> str:
    y = r.choice([2025, 2026])
    return f"{y}年{r.randint(1, 12)}月{r.randint(1, 28)}日"


def _reg(r: random.Random) -> str:
    return "T" + "".join(str(r.randint(0, 9)) for _ in range(13))


def _items(r: random.Random, n: int) -> tuple[list[DocLine], int]:
    out, subtotal = [], 0
    for name, unit in r.sample(ITEMS, n):
        qty = r.choice([1, 2, 5, 10, 12, 24, 50, 100, 120, 1200])
        price = r.choice([18, 45, 120, 350, 980, 1500, 2400, 12000, 38000])
        amt = qty * price
        subtotal += amt
        out.append(
            DocLine(
                f"{name}  {qty:,}{unit} × {_yen(price)} = {_yen(amt)}",
                {"line_amount": _yen(amt)},
                size=26,
                indent=20,
            )
        )
    return out, subtotal


def invoice(r: random.Random) -> Document:
    to, frm = r.sample(COMPANIES, 2)
    date, due, reg = _date(r), _date(r), _reg(r)
    no = f"INV-{r.randint(2025, 2026)}-{r.randint(1, 9999):04d}"
    items, sub = _items(r, r.randint(3, 6))
    tax = sub // 10
    total = sub + tax
    return Document(
        "invoice",
        [
            DocLine("請求書", size=46, bold=True),
            DocLine(f"請求書番号: {no}", {"doc_no": no}),
            DocLine(f"{to} 御中", {"to": to}),
            DocLine(f"請求日: {date}", {"date": date}),
            DocLine(f"{frm}", {"from": frm}),
            DocLine(f"登録番号: {reg}", {"reg_no": reg}),
            DocLine("下記のとおりご請求申し上げます。", size=26),
            *items,
            DocLine(f"小計: {_yen(sub)}", {"subtotal": _yen(sub)}),
            DocLine(f"消費税(10%): {_yen(tax)}", {"tax": _yen(tax)}),
            DocLine(
                f"合計金額: {_yen(total)}-", {"total": _yen(total)}, size=34, bold=True
            ),
            DocLine(f"お支払期限: {due}", {"due_date": due}),
            DocLine(
                f"振込先: みずほ銀行 本店営業部 普通 {r.randint(1000000, 9999999)}",
                size=26,
            ),
        ],
    )


def purchase_order(r: random.Random) -> Document:
    to, frm = r.sample(COMPANIES, 2)
    date, deliv = _date(r), _date(r)
    no = f"PO-{r.randint(100000, 999999)}"
    items, sub = _items(r, r.randint(3, 6))
    total = sub + sub // 10
    return Document(
        "purchase_order",
        [
            DocLine("注文書", size=46, bold=True),
            DocLine(f"注文番号: {no}", {"doc_no": no}),
            DocLine(f"発注日: {date}", {"date": date}),
            DocLine(f"{to} 御中", {"to": to}),
            DocLine(f"発注者: {frm}", {"from": frm}),
            DocLine("下記のとおり注文いたします。", size=26),
            *items,
            DocLine(
                f"合計(税込): {_yen(total)}", {"total": _yen(total)}, size=34, bold=True
            ),
            DocLine(f"納期: {deliv}", {"due_date": deliv}),
            DocLine(f"納入場所: 第{r.randint(1, 5)}工場 資材受入口", size=26),
        ],
    )


def drawing_notes(r: random.Random) -> Document:
    dwg = f"A-{r.randint(1000, 9999)}"
    rev = f"R{r.randint(0, 5)}"
    notes = r.sample(NOTES, r.randint(4, 7))
    return Document(
        "drawing_notes",
        [
            DocLine("注記", size=40, bold=True),
            DocLine(f"図面番号: {dwg}  改訂: {rev}", {"doc_no": dwg, "revision": rev}),
            *[
                DocLine(f"{i + 1}. {n}", size=28, indent=10)
                for i, n in enumerate(notes)
            ],
            DocLine(f"作成日: {_date(r)}", size=26),
            DocLine(f"一般公差: ±{r.choice(['0.1', '0.2', '0.05'])}", size=26),
        ],
    )


GENERATORS = {
    "invoice": invoice,
    "purchase_order": purchase_order,
    "drawing_notes": drawing_notes,
}
