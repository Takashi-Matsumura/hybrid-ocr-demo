# ocr-worker

AI-OCR × VLM ハイブリッド文字起こしの検証用ワーカー（Python 3.12 / uv）。
エンジン、合成データ、パイプライン（方式 A〜D）、評価、SQLite、UI 向け API を持つ。
すべてローカルで処理し、書類を外部に送らない（初回の OCR モデルのダウンロードのみネットワークを使う）。

## 起動

```sh
cd worker
uv sync
uv run ocr-worker                 # API: http://127.0.0.1:8100（UI は Next.js から /api/w で中継）
scripts/vlm.sh start qwen3-vl-8b  # VLM: 127.0.0.1:8090。8080/8081 は使わない・止めない
scripts/vlm.sh switch glm-ocr     # 切り替え（同時に 1 つだけ）
scripts/vlm.sh stop
```

実行中の run は VLM を自動で切り替える（`auto_switch`）。D は「モデル 1 で対象行を全部 → 切り替え → モデル 2 で食い違いの行だけ」の段階式。

## CLI

```sh
uv run python scripts/gen_synth.py data/datasets/synth-v1 --n-base 6 --overlay
uv run python -m ocr_worker.cli import-synth data/datasets/synth-v1
uv run python -m ocr_worker.cli import-real myscans /path/to/images   # 正解は UI で作る
uv run python -m ocr_worker.cli run --dataset synth-v1 --method A --ocr rapid
uv run python -m ocr_worker.cli run --dataset synth-v1 --method C --vlm qwen3-vl-8b --tau 0.95 --scope all
uv run python -m ocr_worker.cli run --dataset synth-v1 --method D --vlm qwen3-vl-8b,gemma-4-12b
uv run python -m ocr_worker.cli eval <run_id> --norm standard
uv run pytest -q && uv run ruff check src scripts tests
```

## エンジンが実際に返すもの（`scripts/probe_raw.py` / `probe_vlm.py` で確認）

| エンジン | 確信度 | bbox | 備考 |
|---|---|---|---|
| paddle（PaddleOCR 3.4, PP-OCRv5_server, CPU） | 行単位・連続値 | 4 点ポリゴン | 1 ページ数秒 |
| rapid（RapidOCR 3.10, 同じ重みを ONNX） | 行単位 + 文字単位（`return_word_box`） | 行・文字 | paddle より速い |
| vision（Apple Vision, ocrmac） | 行単位・**0.3 / 0.5 / 1.0 しか観測されない** | 正規化・原点左下 | `language_preference=["ja-JP"]` 必須（無いと英語として読む）。`fast` は日本語非対応 |
| VLM（llama-server） | なし（logprobs は取れる） | なし | Gemma 4 は `chat_template_kwargs.enable_thinking=false` が必要（`reasoning_budget:0` は効かない） |

- VLM の `matches_candidate`（自己申告）は文字を変えても true を返すことがあったため、判定には使わない。候補と出力を正規化して直接比べる。
- 再読の出力が候補の 1.5 倍（または +3 文字）を超える長さなら採用せず、`vlm_rejected` として OCR を残す（前後の行の混入・でっち上げ対策）。

## 正規化（`evalkit/normalize.py`）

比較の前に正解と出力の両方へ同じ規則を適用する。評価結果には使った設定を必ず保存する。

| スイッチ | 内容 |
|---|---|
| `nfkc` | NFKC。全角英数記号 → 半角、半角カナ → 全角、`￥` → `¥` |
| `yen` | `1,000円` → `¥1,000`、`\` → `¥` |
| `hyphens` | U+2010〜2015・U+2212・`－` → `-`。`ー` は前後が英数字のときだけ `-`（カナ語の中は変えない） |
| `times` | 英数字に挟まれた `×`/`✕`、数字に挟まれた `x`/`X` → `×` |
| `whitespace` | `keep` / `collapse` / `remove` |

プロファイル: `strict`（何もしない）/ `nfkc`（NFKC + 空白の圧縮）/ `standard`（全部 + 空白除去・既定）。
`単` と `单` のような字形の近い別字は**揃えない**（本物の誤読なので）。

## 指標の定義（`evalkit/metrics.py`）

- **CER** = (置換 + 削除 + 挿入) / 正解の文字数。ページ単位で、行を読み順に並べ `\n` でつないで整列する。改行だけの差は数えない。
- **改悪率** = OCR で正しかった正解文字のうち、最終結果で誤りになった割合。**改善率** = OCR で誤っていた正解文字のうち、正しくなった割合。
  正しさは文字単位の整列で、正解の文字が `equal` で対応したかで決める。挿入（正解に無い文字）は位置に紐づかないので
  別に数え、OCR より増えた分を「余計な挿入」とする。
- **項目の完全一致**: 正解の項目値の範囲が、過不足なく `equal` で対応し、範囲の中に挿入が無いとき正解。
- **CER（人の確認後）**: 人の確認に回った行を正解に置き換えた場合の楽観的な上限。通常の CER はその行を OCR の読みのまま数える。
- **行の検出漏れ**: 出力のどの行とも bbox で対応しない正解行の割合。ハイブリッドでは救えない誤り。
- **信頼性曲線**: OCR の各行を bbox で正解行に対応させ、確信度の区間ごとに「正規化後の完全一致」の割合を出す。
- **τ の曲線**: VLM の再読は τ に依存しない（入力は切り出し画像・候補・前後の OCR 行）。キャッシュした回答で各 τ を再判定する。
  `reread_scope=all`（全行を再読）なら全域で正確。`routed` の場合、再読していない行が τ 未満に入る点は `exact=false`。
- **ピークメモリ**: worker と llama-server の RSS を 0.2 秒ごとにサンプリングした最大値。llama-server の RSS は mmap した重みを含む
  （同じプロセスでも macOS `footprint` の phys_footprint はずっと小さく出る）。2 つの値を混ぜない。

## 既知の制約

- 合成データのベースが少ないと（既定 6 枚）、1 行の検出漏れで劣化レベル間の順位が入れ替わる。比較には `--n-base 30` 以上を推奨。
- granite-docling は未実装。
