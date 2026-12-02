# Hybrid OCR Bench

「AI-OCR で読む → 確信度で振り分ける → 確信度の低い行だけ VLM で再読する → 突き合わせて確定する」という
ハイブリッド構成が、OCR 単独・VLM 単独より正確かを**数値で**検証するためのデモです。
モデルの組み合わせを替えて同じ入力で比べられることを重視しています。すべてローカルで動き、書類を外部に送りません。

- 調査結果（中間報告）: [docs/findings-2026-12-03.md](docs/findings-2026-12-03.md)
- ワーカー（エンジン・評価・指標の定義）: [worker/README.md](worker/README.md)

## 構成

| 層 | 中身 |
|---|---|
| UI | Next.js 16（App Router）。実験の設定と実行 / 結果の一覧と τ 曲線 / 1 ページの詳細（出所の色分け・差分・正解の修正） |
| ワーカー | Python 3.12 + FastAPI（127.0.0.1:8100）。OCR・VLM の呼び出し、パイプライン、評価、SQLite |
| OCR | PaddleOCR PP-OCRv5（PaddlePaddle / RapidOCR の ONNX）、Apple Vision（ocrmac） |
| VLM | llama.cpp `llama-server` の OpenAI 互換 API（127.0.0.1:8090、同時に 1 モデル） |

比べる方式:

- **A** OCR のみ
- **B** VLM のみ（ページ全体）
- **C** ハイブリッド（再読 1 モデル。食い違いは VLM 採用 / OCR 採用 / 人の確認から選ぶ）
- **D** ハイブリッド（2 モデルで合議）

## 動かし方

前提: macOS（Apple Silicon）、Node.js、[uv](https://docs.astral.sh/uv/)、`llama-server`、GGUF モデル
（Qwen3-VL-8B / Gemma-4-12B / GLM-OCR。置き場所は `worker/scripts/vlm.sh` を参照）。

```sh
# ワーカー
cd worker && uv sync
uv run python scripts/gen_synth.py data/datasets/synth-v1 --n-base 6
uv run python -m ocr_worker.cli import-synth data/datasets/synth-v1
uv run ocr-worker                      # 127.0.0.1:8100

# UI（別ターミナル）
npm install && npm run dev             # http://localhost:3000
```

CLI だけでも実行・評価できます（`worker/README.md` を参照）。

## 検証

```sh
cd worker && uv run pytest -q && uv run ruff check src scripts tests
npx tsc --noEmit && npm run lint
```

## ライセンス

MIT
