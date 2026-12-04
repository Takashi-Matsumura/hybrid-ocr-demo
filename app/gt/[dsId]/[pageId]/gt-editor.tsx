"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ms, type GTLine, type PageInfo, type PageSummary } from "../../../lib/api";

type Row = GTLine & { key: number };
type Box = [number, number, number, number];

const ENGINES = [
  { id: "vision", label: "Apple Vision（速い）" },
  { id: "rapid", label: "RapidOCR" },
  { id: "paddle", label: "PaddleOCR" },
];

let nextKey = 1;
const toRows = (lines: GTLine[]): Row[] => lines.map((l) => ({ ...l, fields: l.fields ?? {}, key: nextKey++ }));

export function GtEditor({ dsId, pageId }: { dsId: number; pageId: number }) {
  const router = useRouter();
  const [page, setPage] = useState<PageInfo | null>(null);
  const [siblings, setSiblings] = useState<PageSummary[]>([]);
  const [rows, setRows] = useState<Row[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [engine, setEngine] = useState("vision");
  const [armReplace, setArmReplace] = useState(false);
  const [drawMode, setDrawMode] = useState(false);
  const [drag, setDrag] = useState<Box | null>(null);
  const [zoom, setZoom] = useState(100);
  const svgRef = useRef<SVGSVGElement>(null);
  const inputs = useRef(new Map<number, HTMLTextAreaElement>());

  const load = useCallback(() => {
    api.page(pageId).then(
      (p) => {
        setErr(null);
        setPage(p);
        setRows(toRows(p.gt?.lines ?? []));
        setDirty(false);
        setSel(null);
        setArmReplace(false);
      },
      (e: Error) => setErr(e.message),
    );
  }, [pageId]);

  useEffect(load, [load]);
  useEffect(() => {
    api.datasetPages(dsId).then(setSiblings, () => {});
  }, [dsId, page?.gt_source]);

  // leaving with unsaved edits
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  const idx = siblings.findIndex((p) => p.id === pageId);
  const prev = idx > 0 ? siblings[idx - 1] : null;
  const next = idx >= 0 && idx < siblings.length - 1 ? siblings[idx + 1] : null;

  const update = (fn: (r: Row[]) => Row[]) => {
    setRows(fn);
    setDirty(true);
    setMsg(null);
  };

  const save = useCallback(
    async (thenGo?: number) => {
      if (!page) return;
      const keep = rows.filter((r) => r.text.trim() !== "");
      const dropped = rows.length - keep.length;
      setBusy("save");
      try {
        await api.putGT(
          page.id,
          keep.map(({ text, bbox, fields }) => ({ text, bbox, fields })),
        );
        setDirty(false);
        if (thenGo != null) {
          router.push(`/gt/${dsId}/${thenGo}`);
          return;
        }
        load();
        setMsg(`保存しました（${keep.length} 行${dropped ? `、空の ${dropped} 行は除外` : ""}）`);
      } catch (e) {
        setErr((e as Error).message);
      } finally {
        setBusy(null);
      }
    },
    [page, rows, dsId, router, load],
  );

  // Cmd/Ctrl+S
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (dirty && !busy) void save();
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [dirty, busy, save]);

  async function draft() {
    if (!page) return;
    if (rows.length > 0 && !armReplace) {
      setArmReplace(true);
      return;
    }
    setArmReplace(false);
    setBusy("draft");
    setErr(null);
    try {
      const d = await api.gtDraft(page.id, engine);
      update(() => toRows(d.lines.map((l) => ({ text: l.text, bbox: l.bbox, fields: {} }))));
      setSel(null);
      setMsg(`${d.engine} で ${d.lines.length} 行の下書きを作りました（${ms(d.latency_ms)}）。まだ保存していません。`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function sortByPosition() {
    update((rs) => {
      const withBox = rs.filter((r) => r.bbox);
      const noBox = rs.filter((r) => !r.bbox);
      // same visual row when vertical centers are within half a typical line height
      const hs = withBox.map((r) => r.bbox![3] - r.bbox![1]).sort((a, b) => a - b);
      const tol = (hs[Math.floor(hs.length / 2)] ?? 20) / 2;
      const cy = (r: Row) => (r.bbox![1] + r.bbox![3]) / 2;
      withBox.sort((a, b) => (Math.abs(cy(a) - cy(b)) <= tol ? a.bbox![0] - b.bbox![0] : cy(a) - cy(b)));
      return [...withBox, ...noBox];
    });
    setSel(null);
  }

  function move(i: number, d: -1 | 1) {
    const j = i + d;
    if (j < 0 || j >= rows.length) return;
    update((rs) => {
      const c = [...rs];
      [c[i], c[j]] = [c[j], c[i]];
      return c;
    });
    setSel(j);
  }

  function remove(i: number) {
    update((rs) => rs.filter((_, k) => k !== i));
    setSel(null);
  }

  function insertAfter(i: number | null) {
    const at = i == null ? rows.length : i + 1;
    const row: Row = { text: "", bbox: null, fields: {}, key: nextKey++ };
    update((rs) => [...rs.slice(0, at), row, ...rs.slice(at)]);
    setSel(at);
    setDrawMode(true);
    setTimeout(() => inputs.current.get(row.key)?.focus(), 0);
  }

  // drawing a bbox for the selected line
  function toImage(e: React.PointerEvent): [number, number] {
    const svg = svgRef.current!;
    const r = svg.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * page!.width;
    const y = ((e.clientY - r.top) / r.height) * page!.height;
    return [Math.max(0, Math.min(page!.width, x)), Math.max(0, Math.min(page!.height, y))];
  }
  function onDown(e: React.PointerEvent) {
    if (!drawMode || sel == null) return;
    e.preventDefault();
    (e.target as Element).setPointerCapture(e.pointerId);
    const [x, y] = toImage(e);
    setDrag([x, y, x, y]);
  }
  function onMove(e: React.PointerEvent) {
    if (!drag) return;
    const [x, y] = toImage(e);
    setDrag([drag[0], drag[1], x, y]);
  }
  function onUp() {
    if (!drag || sel == null) return setDrag(null);
    const b: Box = [
      Math.min(drag[0], drag[2]),
      Math.min(drag[1], drag[3]),
      Math.max(drag[0], drag[2]),
      Math.max(drag[1], drag[3]),
    ];
    setDrag(null);
    if (b[2] - b[0] < 3 || b[3] - b[1] < 3) return; // a click, not a drag
    const r = b.map((v) => Math.round(v * 10) / 10);
    update((rs) => rs.map((row, k) => (k === sel ? { ...row, bbox: r } : row)));
    setDrawMode(false);
    const key = rows[sel]?.key;
    if (key != null) setTimeout(() => inputs.current.get(key)?.focus(), 0);
  }

  if (err && !page) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!page) return <p className="text-sm">読み込み中…</p>;

  const stroke = Math.max(1.5, page.width / 400);
  const fontSize = Math.max(10, page.width / 45);
  const selRow = sel != null ? rows[sel] : null;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-4">
        <Link href={`/gt/${dsId}`} className="text-sm underline">
          ← ページ一覧
        </Link>
        <h1 className="text-xl font-semibold">
          {page.page_key}
          <span className="ml-2 text-sm font-normal text-[var(--text-secondary)]">
            {page.width}×{page.height} · 正解: {page.gt_source ? `保存済み（${page.gt?.lines.length ?? 0} 行）` : "未作成"}
            {idx >= 0 && ` · ${idx + 1} / ${siblings.length}`}
          </span>
        </h1>
        <div className="ml-auto flex gap-2">
          {prev && (
            <Link className="ghost" href={`/gt/${dsId}/${prev.id}`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              ← 前
            </Link>
          )}
          {next && (
            <Link className="ghost" href={`/gt/${dsId}/${next.id}`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              次 →
            </Link>
          )}
        </div>
      </div>

      <div className="card flex flex-wrap items-center gap-3 py-2">
        <label className="field flex-row items-center">
          下書きに使う OCR
          <select value={engine} onChange={(e) => setEngine(e.target.value)}>
            {ENGINES.map((x) => (
              <option key={x.id} value={x.id}>
                {x.label}
              </option>
            ))}
          </select>
        </label>
        <button className="ghost" disabled={busy != null} onClick={draft}>
          {busy === "draft" ? "読み取り中…" : armReplace ? "今の行をすべて置き換える（もう一度押す）" : "OCR で下書き"}
        </button>
        {armReplace && (
          <button className="ghost" onClick={() => setArmReplace(false)}>
            やめる
          </button>
        )}
        <button className="ghost" disabled={rows.length < 2} onClick={sortByPosition}>
          位置順に並べ替え
        </button>
        <button className="ghost" onClick={() => insertAfter(sel)}>
          行を追加
        </button>
        <label className="field flex-row items-center">
          表示
          <input type="range" min={50} max={300} step={10} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
          <span className="num w-10">{zoom}%</span>
        </label>
        <div className="ml-auto flex items-center gap-2">
          {dirty && <span className="text-xs text-[var(--prov-human)]">未保存の変更あり</span>}
          <button className="primary" disabled={!dirty || busy != null} onClick={() => save()}>
            {busy === "save" ? "保存中…" : "保存（⌘S）"}
          </button>
          {next && (
            <button className="ghost" disabled={busy != null} onClick={() => (dirty ? save(next.id) : router.push(`/gt/${dsId}/${next.id}`))}>
              {dirty ? "保存して次へ" : "次へ"}
            </button>
          )}
        </div>
      </div>
      {msg && <p className="text-sm text-[var(--text-secondary)]">{msg}</p>}
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="card self-start p-2">
          <div className="mb-1 text-xs text-[var(--text-secondary)]">
            {drawMode && sel != null
              ? `行 ${sel + 1} の範囲を画像上でドラッグしてください`
              : "枠をクリックすると行を選べます。数字は行番号です。"}
          </div>
          <div className="max-h-[78vh] overflow-auto">
            <div className="relative" style={{ width: `${zoom}%` }}>
              {/* eslint-disable-next-line @next/next/no-img-element -- local worker image, dimensions known */}
              <img src={api.imageUrl(page.id)} alt={page.page_key} className="block w-full select-none" draggable={false} />
              <svg
                ref={svgRef}
                viewBox={`0 0 ${page.width} ${page.height}`}
                className={`absolute inset-0 h-full w-full ${drawMode && sel != null ? "cursor-crosshair" : ""}`}
                onPointerDown={onDown}
                onPointerMove={onMove}
                onPointerUp={onUp}
              >
                {rows.map((r, i) =>
                  r.bbox ? (
                    <g key={r.key} onClick={() => !drawMode && setSel(i)} className={drawMode ? "" : "cursor-pointer"}>
                      <rect
                        x={r.bbox[0]}
                        y={r.bbox[1]}
                        width={r.bbox[2] - r.bbox[0]}
                        height={r.bbox[3] - r.bbox[1]}
                        fill={sel === i ? "var(--prov-ocr)" : "transparent"}
                        fillOpacity={sel === i ? 0.15 : 0}
                        stroke={sel === i ? "var(--prov-consensus)" : "var(--prov-ocr)"}
                        strokeWidth={sel === i ? stroke * 2 : stroke}
                      >
                        <title>
                          {i + 1}: {r.text}
                        </title>
                      </rect>
                      <text
                        x={r.bbox[0]}
                        y={r.bbox[1] - stroke}
                        fontSize={fontSize}
                        fill={sel === i ? "var(--prov-consensus)" : "var(--prov-ocr)"}
                        style={{ paintOrder: "stroke", stroke: "white", strokeWidth: fontSize / 5 }}
                      >
                        {i + 1}
                      </text>
                    </g>
                  ) : null,
                )}
                {drag && (
                  <rect
                    x={Math.min(drag[0], drag[2])}
                    y={Math.min(drag[1], drag[3])}
                    width={Math.abs(drag[2] - drag[0])}
                    height={Math.abs(drag[3] - drag[1])}
                    fill="none"
                    stroke="var(--prov-consensus)"
                    strokeDasharray={`${stroke * 3} ${stroke * 2}`}
                    strokeWidth={stroke * 2}
                  />
                )}
              </svg>
            </div>
          </div>
        </div>

        <div className="card flex max-h-[85vh] flex-col gap-2 self-start overflow-hidden">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">正解の行（{rows.length}）</h2>
            <span className="text-xs text-[var(--text-secondary)]">画像に見えるとおりに入力します（正規化は評価時に行います）</span>
          </div>
          {/* fixed-height slot so selecting a line never shifts the list under the pointer */}
          <div className="flex h-[112px] shrink-0 items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
            {selRow?.bbox ? (
              <Crop pageId={page.id} page={page} bbox={selRow.bbox} />
            ) : (
              <span className="text-xs text-[#666]">
                {sel == null ? "行を選ぶと、その部分を拡大して表示します" : "この行には範囲がありません（「範囲なし」を押して画像上でドラッグ）"}
              </span>
            )}
          </div>
          <div className="overflow-y-auto">
            {rows.length === 0 && (
              <p className="py-6 text-center text-sm text-[var(--text-secondary)]">
                まだ行がありません。「OCR で下書き」で読み取り結果を入れてから直すか、「行を追加」で 1 行ずつ入力します。
              </p>
            )}
            <ol className="flex flex-col">
              {rows.map((r, i) => (
                <li
                  key={r.key}
                  className={`flex items-start gap-2 border-b border-[var(--hairline)] px-1 py-1 ${sel === i ? "bg-[var(--diff-good-bg)]" : ""}`}
                  onClick={() => setSel(i)}
                >
                  <span className="num w-7 pt-1 text-right text-xs text-[var(--text-secondary)]">{i + 1}</span>
                  <textarea
                    ref={(el) => {
                      if (el) inputs.current.set(r.key, el);
                      else inputs.current.delete(r.key);
                    }}
                    rows={1}
                    value={r.text}
                    onFocus={() => setSel(i)}
                    onChange={(e) => {
                      const text = e.target.value.replace(/\n/g, "");
                      update((rs) => rs.map((x, k) => (k === i ? { ...x, text } : x)));
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                        e.preventDefault();
                        const n = rows[i + (e.shiftKey ? -1 : 1)];
                        if (n) inputs.current.get(n.key)?.focus();
                      }
                    }}
                    className="min-w-0 flex-1 resize-none rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1 text-sm"
                  />
                  <div className="flex shrink-0 items-center gap-1 pt-0.5 text-xs">
                    <button
                      className={`ghost !px-1.5 !py-0.5 ${!r.bbox ? "text-[var(--prov-human)]" : ""}`}
                      title="画像上で範囲を引き直す"
                      onClick={(e) => {
                        e.stopPropagation();
                        setSel(i);
                        setDrawMode(true);
                      }}
                    >
                      {r.bbox ? "範囲" : "範囲なし"}
                    </button>
                    <button className="ghost !px-1.5 !py-0.5" title="上へ" disabled={i === 0} onClick={(e) => (e.stopPropagation(), move(i, -1))}>
                      ↑
                    </button>
                    <button
                      className="ghost !px-1.5 !py-0.5"
                      title="下へ"
                      disabled={i === rows.length - 1}
                      onClick={(e) => (e.stopPropagation(), move(i, 1))}
                    >
                      ↓
                    </button>
                    <button className="ghost !px-1.5 !py-0.5" title="この下に行を追加" onClick={(e) => (e.stopPropagation(), insertAfter(i))}>
                      ＋
                    </button>
                    <button
                      className="ghost !px-1.5 !py-0.5 text-[var(--diff-bad)]"
                      title="この行を削除"
                      onClick={(e) => (e.stopPropagation(), remove(i))}
                    >
                      ×
                    </button>
                  </div>
                </li>
              ))}
            </ol>
          </div>
          <p className="text-xs text-[var(--text-secondary)]">
            Enter で次の行、Shift+Enter で前の行へ移ります。空の行は保存時に除外されます。読み取り順は「位置順に並べ替え」で上から順にそろいます。
          </p>
        </div>
      </div>
    </div>
  );

  function confirmLeave() {
    return window.confirm("保存していない変更があります。破棄して移動しますか？");
  }
}

function Crop({ pageId, page, bbox }: { pageId: number; page: PageInfo; bbox: number[] }) {
  // enlarged view of the selected line, padded a little; the SVG viewBox fits it to the slot (max 8x)
  const pad = Math.max(4, (bbox[3] - bbox[1]) * 0.25);
  const x0 = Math.max(0, bbox[0] - pad);
  const y0 = Math.max(0, bbox[1] - pad);
  const x1 = Math.min(page.width, bbox[2] + pad);
  const y1 = Math.min(page.height, bbox[3] + pad);
  const w = x1 - x0;
  const h = y1 - y0;
  if (w <= 0 || h <= 0) return null;
  return (
    <svg
      viewBox={`${x0} ${y0} ${w} ${h}`}
      preserveAspectRatio="xMidYMid meet"
      className="block h-full max-h-[104px] w-full p-1"
      style={{ maxWidth: w * 8, imageRendering: Math.min(104 / h, 8) > 2 ? "pixelated" : "auto" }}
    >
      <image href={api.imageUrl(pageId)} x={0} y={0} width={page.width} height={page.height} />
    </svg>
  );
}
