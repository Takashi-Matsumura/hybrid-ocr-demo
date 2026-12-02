"""Make sure the requested VLM is the one loaded on our port (switching via scripts/vlm.sh)."""

from __future__ import annotations

import subprocess

import httpx

from .store import ROOT

GGUF = {
    "qwen3-vl-8b": "Qwen3VL-8B-Instruct-Q4_K_M.gguf",
    "gemma-4-12b": "gemma-4-12b-it-Q4_K_M.gguf",
    "glm-ocr": "GLM-OCR-f16.gguf",
}


def loaded_gguf(port: int) -> str | None:
    try:
        props = httpx.get(f"http://127.0.0.1:{port}/props", timeout=5).json()
    except httpx.HTTPError:
        return None
    return str(props.get("model_path", "")).split("/")[-1] or None


def ensure_model(model: str, port: int = 8090, auto_switch: bool = True) -> str:
    if port in (8080, 8081):
        raise ValueError("refusing another project's port")
    want = GGUF[model]
    have = loaded_gguf(port)
    if have == want:
        return have
    if not auto_switch:
        raise RuntimeError(
            f"VLM on :{port} is {have!r}, need {want!r} (auto_switch off)"
        )
    subprocess.run(
        [str(ROOT / "scripts" / "vlm.sh"), "switch", model],
        check=True,
        env={
            "VLM_PORT": str(port),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin",
            "HOME": str(__import__("pathlib").Path.home()),
        },
    )
    have = loaded_gguf(port)
    if have != want:
        raise RuntimeError(f"switch failed: have {have!r}")
    return have
