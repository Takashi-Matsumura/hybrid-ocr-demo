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


def prepare_crop(image: Image.Image, bbox: BBox, min_height: int = 0) -> Image.Image:
    """Padded line crop; upscaled (LANCZOS) when shorter than ``min_height`` px."""
    box = expand_bbox(bbox, image.width, image.height)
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
