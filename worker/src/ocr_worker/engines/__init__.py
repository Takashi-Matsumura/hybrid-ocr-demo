from .base import BBox, Char, Engine, Line, ReadResult
from .ocr import PaddleEngine, RapidEngine, VisionEngine
from .vlm import VLMEngine

OCR_ENGINES = {"paddle": PaddleEngine, "rapid": RapidEngine, "vision": VisionEngine}
VLM_MODELS = ("qwen3-vl-8b", "gemma-4-12b", "glm-ocr")


def make_ocr(name: str) -> Engine:
    return OCR_ENGINES[name]()


__all__ = [
    "OCR_ENGINES",
    "VLM_MODELS",
    "BBox",
    "Char",
    "Engine",
    "Line",
    "PaddleEngine",
    "RapidEngine",
    "ReadResult",
    "VLMEngine",
    "VisionEngine",
    "make_ocr",
]
