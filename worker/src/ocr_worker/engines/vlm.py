"""VLM engines via llama-server's OpenAI-compatible API (one model at a time on :8090).

Two operations:
- ``read(image)``: whole-page transcription (method B). No bbox, no confidence.
- ``reread(image, bbox, candidate, context)``: verify/correct one OCR line,
  output constrained to JSON. The VLM never rewrites the whole page.
"""

from __future__ import annotations

import base64
import io
import json
import math
from dataclasses import dataclass

import httpx
from PIL import Image

from .base import BBox, Line, ReadResult, Timer

FORBIDDEN_PORTS = {8080, 8081}

# per-model request quirks, measured in scripts/probe_vlm.py
MODEL_EXTRA: dict[str, dict] = {
    # Gemma 4 thinks by default and spends the token budget on it -> empty content
    "gemma-4-12b": {"chat_template_kwargs": {"enable_thinking": False}},
}

PAGE_PROMPT = "画像内の文字をすべて、上から順に1行ずつ、そのまま書き起こしてください。説明や装飾は不要です。"
PAGE_PROMPT_GLM = "Text Recognition:"

REREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "matches_candidate": {"type": "boolean"},
    },
    "required": ["text", "matches_candidate"],
}


def _data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def expand_bbox(
    b: BBox, W: int, H: int, pad_ratio: float = 0.25, min_pad: int = 8
) -> BBox:
    """Widen a line bbox a little (mostly vertically) so clipped strokes are visible."""
    x0, y0, x1, y1 = b
    ph = max(min_pad, (y1 - y0) * pad_ratio)
    pw = max(min_pad, (y1 - y0) * pad_ratio)
    return (max(0, x0 - pw), max(0, y0 - ph), min(W, x1 + pw), min(H, y1 + ph))


def reread_prompt(candidate: str, before: str | None, after: str | None) -> str:
    ctx = []
    if before:
        ctx.append(f"直前の行: 「{before}」")
    if after:
        ctx.append(f"直後の行: 「{after}」")
    ctx_s = (
        ("\n参考（この画像には含まれない前後の行）:\n" + "\n".join(ctx)) if ctx else ""
    )
    return (
        "この画像は書類の1行を切り出したものです。\n"
        f"OCR の読み候補: 「{candidate}」{ctx_s}\n"
        "画像の文字と候補を1文字ずつ照合してください。"
        "候補が画像と完全に一致すれば候補をそのまま text に入れ matches_candidate を true に、"
        "違えば画像に書かれている文字列だけを text に入れ matches_candidate を false にしてください。"
        "画像に無い文字を補ったり、前後の行の文字を入れたりしないでください。JSON だけを返してください。"
    )


BLIND_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}

REREAD_MODES = ("verify", "blind")


def blind_prompt() -> str:
    """No OCR candidate, no neighbour lines: the VLM reads the crop on its own."""
    return (
        "この画像は書類の1行を切り出したものです。"
        "画像に書かれている文字列を、1文字も足したり省いたりせず、そのまま text に入れて JSON で返してください。"
        "読めない文字があっても推測で補わないでください。"
    )


def reread_spec(
    mode: str, candidate: str, before: str | None, after: str | None
) -> tuple[str, dict]:
    if mode == "verify":
        return reread_prompt(candidate, before, after), REREAD_SCHEMA
    if mode == "blind":
        return blind_prompt(), BLIND_SCHEMA
    raise ValueError(f"unknown reread mode {mode}")


# a stamp often sticks out of the box drawn around it (the box is fixed on a template, where the stamp
# lands is not), so its crop gets a margin of this share of the box's longer side on every side
STAMP_PAD = 0.4


def stamp_bbox(b: BBox, W: int, H: int, pad: float = STAMP_PAD) -> BBox:
    """The box widened on every side by ``pad`` x its longer side, to take in a stamp that sticks out."""
    x0, y0, x1, y1 = b
    p = pad * max(x1 - x0, y1 - y0)
    return (max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p))


def prepare_crop(image: Image.Image, bbox: BBox, min_height: int = 0, stamp: bool = False) -> Image.Image:
    """Padded line crop; upscaled (LANCZOS) when shorter than ``min_height`` px. ``stamp``: the wide stamp margin."""
    box = stamp_bbox(bbox, image.width, image.height) if stamp else expand_bbox(bbox, image.width, image.height)
    crop = image.crop(tuple(round(v) for v in box))
    if min_height and crop.height < min_height:
        k = min_height / crop.height
        crop = crop.resize((round(crop.width * k), min_height), Image.LANCZOS)
    return crop


@dataclass
class RereadResult:
    text: str
    # model's self-report; NOT used for decisions (observed to say true while
    # changing characters). Decisions compare text vs candidate directly.
    matches_candidate: bool | None
    latency_ms: float
    mean_logprob: (
        float | None
    )  # mean token logprob of the "text" value region (approx.)
    raw: str


class VLMEngine:
    def __init__(self, model_key: str, port: int = 8090, timeout: float = 600):
        if port in FORBIDDEN_PORTS:
            raise ValueError(f"port {port} belongs to another project")
        self.name = "vlm"
        self.model = model_key
        self.base = f"http://127.0.0.1:{port}"
        self.timeout = timeout

    def check_loaded(self) -> str:
        """Return the gguf filename the server is running; raise if unreachable."""
        props = httpx.get(f"{self.base}/props", timeout=10).json()
        return str(props.get("model_path", "")).split("/")[-1]

    def _chat(self, content: list, **extra) -> dict:
        body = {
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            **MODEL_EXTRA.get(self.model, {}),
            **extra,
        }
        r = httpx.post(
            f"{self.base}/v1/chat/completions", json=body, timeout=self.timeout
        )
        r.raise_for_status()
        return r.json()

    def read(self, image: Image.Image, region: BBox | None = None) -> ReadResult:
        img = image.crop(tuple(int(v) for v in region)) if region else image
        prompt = PAGE_PROMPT_GLM if self.model == "glm-ocr" else PAGE_PROMPT
        with Timer() as t:
            res = self._chat(
                [
                    {"type": "image_url", "image_url": {"url": _data_url(img)}},
                    {"type": "text", "text": prompt},
                ],
                max_tokens=4096,
            )
        text = res["choices"][0]["message"].get("content") or ""
        lines = [Line(text=s, bbox=None, confidence=None) for s in _split_page(text)]
        return ReadResult(
            lines=lines,
            latency_ms=t.ms,
            engine=self.name,
            model=self.model,
            raw={"content": text, "usage": res.get("usage")},
        )

    def reread(
        self,
        image: Image.Image,
        bbox: BBox,
        candidate: str,
        before: str | None = None,
        after: str | None = None,
        mode: str = "verify",
        min_height: int = 0,
    ) -> RereadResult:
        crop = prepare_crop(image, bbox, min_height)
        prompt, schema = reread_spec(mode, candidate, before, after)
        with Timer() as t:
            res = self._chat(
                [
                    {"type": "image_url", "image_url": {"url": _data_url(crop)}},
                    {"type": "text", "text": prompt},
                ],
                max_tokens=256,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "reread", "schema": schema},
                },
                logprobs=True,
            )
        ch = res["choices"][0]
        raw = ch["message"].get("content") or ""
        text, match = _parse_reread(raw, candidate)
        lps = [
            tok["logprob"] for tok in ((ch.get("logprobs") or {}).get("content") or [])
        ]
        mean_lp = sum(lps) / len(lps) if lps else None
        if mean_lp is not None and not math.isfinite(mean_lp):
            mean_lp = None
        return RereadResult(text, match, t.ms, mean_lp, raw)


FIELD_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "string"}, "struck": {"type": "string"}},
    "required": ["value", "struck"],
}
FIELD_KINDS = ("amount", "date", "code", "count", "other", "text", "choice")
NONE_CHOICE = "なし"
FIELD_SOURCES = ("printed", "handwritten", "stamp")
AUTO_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string"},
        "kind": {"type": "string", "enum": list(FIELD_KINDS)},
        "source": {"type": "string", "enum": list(FIELD_SOURCES)},
        "value": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "struck": {"type": "string"},
    },
    "required": ["label", "kind", "source", "value", "options", "struck"],
}
FIELD_KIND = {
    "amount": "金額です。数字だけを書いてください（カンマ・¥・円は不要）。1 桁ずつ枡目に書かれていても、つなげて 1 つの数にしてください",
    "date": "日付です。書かれているとおりに書いてください（例: 5.6.28、令和5年6月30日、R05年度）",
    "code": "番号やコードです。数字・英字・ハイフンを書かれているとおりに書いてください",
    "count": "件数です。数字だけを書いてください",
    "other": "数値です。年度などの文字も含め、書かれているとおりに書いてください",
    "text": "文字です。書かれているとおりに書いてください。チェック欄なら、チェックの付いた項目の文字だけを書いてください",
    "choice": "選択肢の中から丸囲み・チェックされたものを選ぶ欄です。選ばれた選択肢の文字だけを書いてください",
}
FIELD_SOURCE = {"printed": "印字", "handwritten": "手書き", "stamp": "スタンプ（印影）"}
# handwritten corrections: a struck-through word is the old value, the word written beside/above it the new one
STRIKE_NOTE = (
    "取り消し線（横線・二重線・× などで消された文字）は訂正前の文字なので value に入れず、struck に入れてください"
    "。struck に入れるのはこの欄の値の中で消された文字だけで、画像の端に写った隣の欄や上下の行の文字は入れません"
    "（消された文字が無ければ struck は空文字）。訂正後の文字（消された文字の横や上に書き足された文字）だけを value にしてください"
)
STAMP_NOTE = "スタンプ（印影）の場合は、中の文字を上から順にすべて「 / 」で区切って書いてください（例: 領収1 / 5.6.7 / 〇〇支店）"


# the stamp crop is wide (STAMP_PAD), so printed text around the stamp gets in
STAMP_AROUND = "印影は画像の中央にあり、はみ出した部分も印影の一部です。印影の外にある帳票の印字（欄の見出しなど）は含めないでください。"


def field_prompt(name: str, kind: str, source: str) -> str:
    label = f"『{name}』欄" if name else "欄"
    what = STAMP_NOTE if source == "stamp" and kind != "date" else FIELD_KIND.get(kind, FIELD_KIND["other"])
    return (
        f"この画像は帳票の{label}を切り出したものです（{FIELD_SOURCE.get(source, '')}）。"
        f"{what}。"
        "欄の見出しや周りの罫線・他の欄の文字は含めず、値だけを value に入れて JSON で返してください。"
        f"{STRIKE_NOTE}。"
        "空欄なら空文字にしてください。画像に無い文字を作らず、読めない文字は ? にしてください。"
        + (STAMP_AROUND if source == "stamp" else "")
    )


AUTO_PROMPT = (
    "1 枚目は帳票の一部で、赤い枠が対象の欄です。2 枚目は赤い枠の中を拡大したものです。次の 4 つを JSON で返してください。\n"
    "- label: 赤い枠の中の値が何の値かを示す見出し（項目名）。赤い枠の外の左か上にあることが多い。帳票に書かれている文字をそのまま。見当たらなければ空文字\n"
    "- kind: amount（金額）/ date（日付・年度・年月）/ code（番号・コード）/ count（件数）/ other（その他の数値）/ text（文字）/ "
    "choice（いくつかの選択肢の語が並び、そのうちの 1 つに丸（○）が重ねて書かれていたり、チェックが付いていたりする欄。"
    "選択肢は縦書きのことが多い。文字に丸が重なっていたら choice）\n"
    "- source: printed（印字）/ handwritten（手書き）/ stamp（スタンプ・印影。丸や楕円の枠の中に日付や銀行名などが押されたもの。赤い枠がその一部だけでも stamp）\n"
    "- value: 赤い枠の中の値。金額と件数は数字だけ（カンマ・¥・円は不要、枡目の桁はつなげる）。"
    "日付・番号・文字は書かれているとおり。チェック欄はチェックの付いた項目の文字だけ。"
    + STAMP_NOTE
    + "。\n"
    "- options: kind が choice のときだけ、赤い枠の中の選択肢をすべて、並んでいる順に。縦書きの選択肢は上から読んで 1 語にする"
    "（例: 上下に「中」「間」なら 中間）。choice でなければ空の配列。\n"
    "- struck: 赤い枠の中で取り消し線（横線・二重線・× など）で消された文字。消された文字は value に入れない（訂正後の文字だけを value にする）。"
    "無ければ空文字。\n"
    "画像に無い文字を作らず、読めない文字は ? にしてください"
)


def choice_prompt(name: str, options: list[str]) -> str:
    label = f"『{name}』欄" if name else "欄"
    return (
        f"この画像は帳票の{label}を切り出したもので、選択肢が並んでいます。選択肢: {'、'.join(options)}。"
        "選択肢は横書きのことも、縦書き（上から読んで 1 語）のこともあります。"
        "丸で囲まれている、チェックや印が付いている選択肢を 1 つ選び、value に入れて JSON で返してください。"
        f"どれにも印がなければ「{NONE_CHOICE}」にしてください。"
    )


def choice_schema(options: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {"value": {"type": "string", "enum": [*options, NONE_CHOICE]}},
        "required": ["value"],
    }


def context_image(image: Image.Image, bbox: BBox, min_height: int = 360) -> Image.Image:
    """The field with its surroundings (where its label usually is), the field outlined in red."""
    from PIL import ImageDraw

    x0, y0, x1, y1 = bbox
    h = max(8.0, y1 - y0)
    w = x1 - x0
    box = (
        max(0, x0 - max(14 * h, 1.5 * w)),
        max(0, y0 - 3 * h),
        min(image.width, x1 + 3 * h),
        min(image.height, y1 + 3 * h),
    )
    ctx = image.crop(tuple(round(v) for v in box)).convert("RGB")
    k = max(1.0, min_height / ctx.height)
    if k > 1:
        ctx = ctx.resize((round(ctx.width * k), round(ctx.height * k)), Image.LANCZOS)
    d = ImageDraw.Draw(ctx)
    lw = max(2, round(ctx.height / 150))
    d.rectangle(
        [(x0 - box[0]) * k - lw, (y0 - box[1]) * k - lw, (x1 - box[0]) * k + lw, (y1 - box[1]) * k + lw],
        outline=(230, 0, 0),
        width=lw,
    )
    return ctx


@dataclass
class FieldResult:
    value: str
    latency_ms: float
    raw: str
    label: str | None = None  # auto mode only
    kind: str | None = None
    source: str | None = None
    options: list[str] | None = None  # choice fields: the options read (auto) or used
    struck: str = ""  # struck-through text the VLM left out of value (a handwritten correction)


def _clean_options(xs: object) -> list[str]:
    out: list[str] = []
    for x in xs if isinstance(xs, list) else []:
        t = str(x).strip()
        if t and t not in out and t != NONE_CHOICE:
            out.append(t)
    return out[:30]


def _read_choice(eng: VLMEngine, crop: Image.Image, name: str, options: list[str]) -> tuple[str, float, str]:
    with Timer() as t:
        res = eng._chat(
            [{"type": "image_url", "image_url": {"url": _data_url(crop)}}, {"type": "text", "text": choice_prompt(name, options)}],
            max_tokens=64,
            response_format={"type": "json_schema", "json_schema": {"name": "choice", "schema": choice_schema(options)}},
        )
    raw = res["choices"][0]["message"].get("content") or ""
    v = str(_json_obj(raw).get("value", "")).strip()
    return ("" if v == NONE_CHOICE else v), t.ms, raw


def _json_obj(raw: str) -> dict:
    s = raw.strip()
    try:
        obj = json.loads(s[s.find("{") : s.rfind("}") + 1])
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def read_field(
    eng: VLMEngine,
    image: Image.Image,
    bbox: BBox,
    name: str,
    kind: str,
    source: str,
    min_height: int = 64,
    auto: bool = False,
    options: list[str] | None = None,
) -> FieldResult:
    """Read one template field (a person-drawn box).

    auto=False: the person's name/kind/source go into the prompt; only the value comes back.
    auto=True: the VLM also sees the surroundings and proposes the label, kind and source.
    choice fields: the VLM picks one of the options (constrained to that list, or "" for none marked);
    in auto mode it first transcribes the options, then picks with a second, constrained call.
    """
    # wide stamp margin only for plain reads: auto mode also sends context_image, which already shows the
    # surroundings, and a wide crop there turned a date stamp's kind into text
    crop = prepare_crop(image, bbox, min_height, stamp=source == "stamp" and not auto)
    opts = _clean_options(options)
    if not auto and kind == "choice" and opts and eng.model != "glm-ocr":
        v, ms, raw = _read_choice(eng, crop, name, opts)
        return FieldResult(v, ms, raw, options=opts)
    if eng.model == "glm-ocr":  # OCR-only model: plain transcription, no JSON, no labels
        with Timer() as t:
            res = eng._chat(
                [
                    {"type": "image_url", "image_url": {"url": _data_url(crop)}},
                    {"type": "text", "text": PAGE_PROMPT_GLM},
                ],
                max_tokens=128,
            )
        raw = res["choices"][0]["message"].get("content") or ""
        return FieldResult(" ".join(_split_page(raw)), t.ms, raw)
    if auto:
        content = [
            {"type": "image_url", "image_url": {"url": _data_url(context_image(image, bbox))}},
            {"type": "image_url", "image_url": {"url": _data_url(crop)}},
            {"type": "text", "text": AUTO_PROMPT},
        ]
        schema, max_tokens = AUTO_SCHEMA, 384
    else:
        content = [
            {"type": "image_url", "image_url": {"url": _data_url(crop)}},
            {"type": "text", "text": field_prompt(name, kind, source)},
        ]
        schema, max_tokens = FIELD_SCHEMA, 160
    with Timer() as t:
        res = eng._chat(
            content,
            max_tokens=max_tokens,
            response_format={"type": "json_schema", "json_schema": {"name": "field", "schema": schema}},
        )
    raw = res["choices"][0]["message"].get("content") or ""
    obj = _json_obj(raw)
    value = str(obj.get("value", raw.strip() if not obj else "")).strip()
    struck_raw = str(obj.get("struck") or "").strip()
    if not auto:
        value, struck = apply_struck(value, struck_raw, kind)
        return FieldResult(value, t.ms, raw, struck=struck)
    k = obj.get("kind") if obj.get("kind") in FIELD_KINDS else None
    src = obj.get("source") if obj.get("source") in FIELD_SOURCES else None
    label = str(obj.get("label", "")).strip()
    if kind == "choice" and opts:  # the person set this up as a choice field: keep it one
        k = "choice"
    value, struck = apply_struck(value, struck_raw, k or kind)
    if k == "choice":
        found = opts or _clean_options(obj.get("options"))  # options the person already set win
        if found:
            v, ms, raw2 = _read_choice(eng, crop, name or label, found)
            return FieldResult(v, t.ms + ms, raw + "\n" + raw2, label, k, src, found)
    return FieldResult(value, t.ms, raw, label, k, src, struck=struck)


NUMERIC_KINDS = ("amount", "date", "code", "count", "other")


def apply_struck(value: str, struck: str, kind: str) -> tuple[str, str]:
    """Clean the VLM's struck-through report and keep it out of value.

    Numeric fields: a struck part without a digit is a neighbouring row that slipped into the crop
    (seen: the 県税 row above an amount), so it is dropped; value is left alone, because removing
    struck digits from a number by substring would corrupt it (struck "5" from "15000").
    Text fields: struck words the VLM still left in value are removed (seen in auto mode).
    """
    parts = struck.split()
    if kind in NUMERIC_KINDS:
        return value, " ".join(p for p in parts if any(c.isdigit() for c in p))
    return drop_struck(value, struck), struck


def drop_struck(value: str, struck: str) -> str:
    """Remove struck-through text the VLM reported but still left in value (seen in auto mode)."""
    if not struck:
        return value
    out = value
    for part in struck.split():  # several struck words may come space-separated
        if part and part in out:
            out = out.replace(part, " ", 1)
    return " ".join(out.split())


def _parse_reread(raw: str, candidate: str) -> tuple[str, bool | None]:
    s = raw.strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[s.find("{") :]
    try:
        obj = json.loads(s[s.find("{") : s.rfind("}") + 1])
        return str(obj.get("text", candidate)), obj.get("matches_candidate")
    except (json.JSONDecodeError, ValueError):
        # unparsable -> keep OCR candidate; recorded as raw for inspection
        return candidate, None


def _split_page(text: str) -> list[str]:
    out = []
    for s in text.splitlines():
        s = s.strip()
        if not s or s.startswith("```"):
            continue
        # strip simple markdown that page models (GLM-OCR) may emit
        s = s.lstrip("#").strip()
        if s.startswith("|") and set(s) <= set("|-: "):
            continue
        out.append(s)
    return out
