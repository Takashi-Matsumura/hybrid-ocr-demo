"""AI-OCR x VLM hybrid transcription benchmark worker."""


def main() -> None:
    import uvicorn

    uvicorn.run("ocr_worker.api:app", host="127.0.0.1", port=8100)
