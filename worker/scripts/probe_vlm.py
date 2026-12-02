"""Probe what the running VLM (llama-server, OpenAI-compatible) returns.

Usage: uv run python scripts/probe_vlm.py <image> [--port 8090]
Runs: (1) whole-page transcription, (2) one-line re-read with JSON schema,
and reports whether logprobs come back (a possible confidence source).
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import time

import httpx
from PIL import Image


def b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def chat(port: int, content: list, **extra) -> tuple[dict, float]:
    t = time.perf_counter()
    r = httpx.post(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            **extra,
        },
        timeout=600,
    )
    r.raise_for_status()
    return r.json(), (time.perf_counter() - t) * 1000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument(
        "--line-bbox", default="80,290,560,330", help="crop for the line test"
    )
    a = ap.parse_args()
    assert a.port not in (8080, 8081)

    props = httpx.get(f"http://127.0.0.1:{a.port}/props", timeout=10).json()
    print(
        "model:",
        props.get("model_path", "?").split("/")[-1],
        "| modalities:",
        props.get("modalities"),
    )

    img = Image.open(a.image).convert("RGB")
    res, ms = chat(
        a.port,
        [
            {"type": "image_url", "image_url": {"url": b64(img)}},
            {
                "type": "text",
                "text": "画像内の文字をすべて、行ごとにそのまま書き起こしてください。説明は不要です。",
            },
        ],
        max_tokens=1024,
    )
    print(f"\n[page] {ms:.0f} ms  usage={res.get('usage')}")
    print(res["choices"][0]["message"]["content"])

    x0, y0, x1, y1 = (int(v) for v in a.line_bbox.split(","))
    crop = img.crop((x0 - 8, y0 - 8, x1 + 8, y1 + 8))
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }
    res, ms = chat(
        a.port,
        [
            {"type": "image_url", "image_url": {"url": b64(crop)}},
            {
                "type": "text",
                "text": "この画像は書類の1行です。OCR の読み候補: 「数量: 1,200個 单価:￥18」。"
                "候補が画像と一致すればそのまま、違えば画像どおりの正しい文字列を text に入れて JSON で返してください。",
            },
        ],
        max_tokens=128,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "reread", "schema": schema},
        },
        logprobs=True,
        top_logprobs=1,
    )
    ch = res["choices"][0]
    print(f"\n[line+json] {ms:.0f} ms  content={ch['message']['content']!r}")
    lp = ch.get("logprobs")
    print(
        "logprobs returned:",
        bool(lp and lp.get("content")),
        "| first tokens:",
        json.dumps(
            [
                (t["token"], round(t["logprob"], 3))
                for t in (lp or {}).get("content", [])[:8]
            ],
            ensure_ascii=False,
        ),
    )


if __name__ == "__main__":
    main()
