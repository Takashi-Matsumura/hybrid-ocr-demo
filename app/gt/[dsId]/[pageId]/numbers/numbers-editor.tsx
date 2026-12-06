"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type NumItem, type NumSource, type NumType, type PageInfo, type PageSummary } from "../../../../lib/api";
import { Crop, scrollToBox } from "../../../crop";

type Box = [number, number, number, number];

const TYPE_LABEL: Record<NumType, string> = {
  amount: "金額",
  date: "日付",
  code: "番号・コード",
  count: "件数",
  other: "年度など",
  text: "文字",
};
const SOURCE_LABEL: Record<NumSource, string> = { printed: "印字", handwritten: "手書き", stamp: "スタンプ" };

export function NumbersEditor({ dsId, pageId }: { dsId: number; pageId: number }) {
  const router = useRouter();
  const [page, setPage] = useState<PageInfo | null>(null);
  const [siblings, setSiblings] = useState<PageSummary[]>([]);
  const [items, setItems] = useState<NumItem[]>([]);
  const [sel, setSel] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [drawMode, setDrawMode] = useState(false);
  const [drag, setDrag] = useState<Box | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const paneRef = useRef<HTMLDivElement>(null);
  const rowRefs = useRef(new Map<string, HTMLTableRowElement>());

  const load = useCallback(() => {
    Promise.all([api.page(pageId), api.numbers(pageId)]).then(
      ([p, n]) => {
        setErr(null);
        setPage(p);
        setItems(n.items);
        setDirty(false);
        setSel(null);
      },
      (e: Error) => setErr(e.message),
    );
  }, [pageId]);
  useEffect(load, [load]);
  useEffect(() => {
    api.datasetPages(dsId).then(setSiblings, () => {});
  }, [dsId, page]);
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  const idx = siblings.findIndex((p) => p.id === pageId);
  const prev = idx > 0 ? siblings[idx - 1] : null;
  const next = idx >= 0 && idx < siblings.length - 1 ? siblings[idx + 1] : null;

  const patch = (i: number, p: Partial<NumItem>) => {
    setItems((xs) => xs.map((x, k) => (k === i ? { ...x, ...p } : x)));
    setDirty(true);
    setMsg(null);
  };

  const save = useCallback(
    async (thenGo?: number) => {
      const keep = items.filter((x) => x.value.trim() !== "");
      setBusy(true);
      try {
        await api.putNumbers(pageId, keep);
        setDirty(false);
        if (thenGo != null) {
          router.push(`/gt/${dsId}/${thenGo}/numbers`);
          return;
        }
        load();
        setMsg(`保存しました（${keep.length} 項目、確認済み ${keep.filter((x) => x.verified).length}）`);
      } catch (e) {
        setErr((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [items, pageId, dsId, router, load],
  );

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

  function add() {
    const used = new Set(items.map((x) => x.id));
    let n = items.length + 1;
    while (used.has(`n${n}`)) n++;
    const item: NumItem = { id: `n${n}`, type: "amount", field: "", value: "", source: "printed", note: "", bbox: null, verified: false };
    setItems((xs) => [...xs, item]);
    setSel(items.length);
    setDrawMode(true);
    setDirty(true);
  }

  function select(i: number) {
    setSel(i);
    rowRefs.current.get(items[i]?.id)?.scrollIntoView({ block: "nearest" });
  }

  function toImage(e: React.PointerEvent): [number, number] {
    const r = svgRef.current!.getBoundingClientRect();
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
  function onUp(e: React.PointerEvent) {
    if (!drag || sel == null) return setDrag(null);
    // the end point comes from this event: the last pointermove may not have re-rendered yet
    const [ex, ey] = toImage(e);
    const b = [Math.min(drag[0], ex), Math.min(drag[1], ey), Math.max(drag[0], ex), Math.max(drag[1], ey)];
    setDrag(null);
    if (b[2] - b[0] < 3 || b[3] - b[1] < 3) return;
    patch(sel, { bbox: b.map((v) => Math.round(v * 10) / 10) });
    setDrawMode(false);
  }

  if (err && !page) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!page) return <p className="text-sm">読み込み中…</p>;
  const stroke = Math.max(1.5, page.width / 400);
  const fontSize = Math.max(10, page.width / 45);
  const nVerified = items.filter((x) => x.verified).length;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-4">
        <Link href={`/gt/${dsId}`} className="text-sm underline">
          ← ページ一覧
        </Link>
        <h1 className="text-xl font-semibold">
          {page.page_key} の数値の正解
          <span className="ml-2 text-sm font-normal text-[var(--text-secondary)]">
            {items.length} 項目 · 確認済み {nVerified}
            {idx >= 0 && ` · ${idx + 1} / ${siblings.length}`}
          </span>
        </h1>
        <Link href={`/gt/${dsId}/${pageId}`} className="text-sm underline">
          行ごとの正解へ
        </Link>
        <div className="ml-auto flex items-center gap-2">
          {prev && (
            <Link className="ghost" href={`/gt/${dsId}/${prev.id}/numbers`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              ← 前
            </Link>
          )}
          {next && (
            <Link className="ghost" href={`/gt/${dsId}/${next.id}/numbers`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              次 →
            </Link>
          )}
        </div>
      </div>

      <div className="card flex flex-wrap items-center gap-3 py-2">
        <button className="ghost" onClick={add}>
          項目を追加
        </button>
        <span className="text-xs text-[var(--text-secondary)]">
          値は帳票に書かれたとおりに入力します（カンマ・年月日・¥ などは採点時に無視します）。確かめた項目に「確認済み」を付けてください。
        </span>
        <div className="ml-auto flex items-center gap-2">
          {dirty && <span className="text-xs text-[var(--prov-human)]">未保存の変更あり</span>}
          <button className="primary" disabled={!dirty || busy} onClick={() => save()}>
            {busy ? "保存中…" : "保存（⌘S）"}
          </button>
          {next && (
            <button className="ghost" disabled={busy} onClick={() => (dirty ? save(next.id) : router.push(`/gt/${dsId}/${next.id}/numbers`))}>
              {dirty ? "保存して次へ" : "次へ"}
            </button>
          )}
        </div>
      </div>
      {msg && <p className="text-sm text-[var(--text-secondary)]">{msg}</p>}
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="card self-start p-2">
          <div className="mb-1 text-xs text-[var(--text-secondary)]">
            {drawMode && sel != null ? `項目 ${sel + 1} の範囲を画像上でドラッグしてください` : "枠をクリックすると項目を選べます。数字は項目番号です。"}
          </div>
          <div ref={paneRef} className="max-h-[80vh] overflow-auto">
            <div className="relative">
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
                {items.map((it, i) =>
                  it.bbox ? (
                    <g key={it.id} onClick={() => !drawMode && select(i)} className={drawMode ? "" : "cursor-pointer"}>
                      <rect
                        x={it.bbox[0]}
                        y={it.bbox[1]}
                        width={it.bbox[2] - it.bbox[0]}
                        height={it.bbox[3] - it.bbox[1]}
                        fill={sel === i ? "var(--prov-ocr)" : "transparent"}
                        fillOpacity={sel === i ? 0.15 : 0}
                        stroke={sel === i ? "var(--prov-consensus)" : it.verified ? "var(--prov-vlm)" : "var(--prov-ocr)"}
                        strokeWidth={sel === i ? stroke * 2 : stroke}
                      >
                        <title>{`${i + 1}: ${it.field} ${it.value}`}</title>
                      </rect>
                      <text
                        x={it.bbox[0]}
                        y={it.bbox[1] - stroke}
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
          <p className="mt-1 text-xs text-[var(--text-secondary)]">枠の色: 青 = 未確認、緑 = 確認済み、橙 = 選択中</p>
        </div>

        <div className="card max-h-[88vh] self-start overflow-auto p-2">
          <table className="data">
            <thead>
              <tr>
                <th>#</th>
                <th>画像</th>
                <th>欄</th>
                <th>種類 / 書かれ方</th>
                <th>値</th>
                <th>確認済み</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, i) => (
                <tr
                  key={it.id}
                  ref={(el) => {
                    if (el) rowRefs.current.set(it.id, el);
                    else rowRefs.current.delete(it.id);
                  }}
                  className={sel === i ? "bg-[var(--diff-good-bg)]" : ""}
                  onClick={() => {
                    setSel(i);
                    scrollToBox(paneRef.current, page, it.bbox);
                  }}
                >
                  <td className="num pt-2 text-xs text-[var(--text-secondary)]">{i + 1}</td>
                  <td className="w-[180px]">
                    <div className="flex h-12 w-[180px] items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
                      {it.bbox ? (
                        <Crop pageId={page.id} page={page} bbox={it.bbox} maxH={44} />
                      ) : (
                        <button
                          className="text-[11px] text-[var(--prov-human)] underline"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSel(i);
                            setDrawMode(true);
                          }}
                        >
                          範囲を指定
                        </button>
                      )}
                    </div>
                  </td>
                  <td>
                    <input
                      value={it.field}
                      onChange={(e) => patch(i, { field: e.target.value })}
                      className="w-32 rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-1 py-0.5 text-xs"
                    />
                    {it.note && <div className="mt-0.5 max-w-40 text-[10px] text-[var(--prov-human)]">{it.note}</div>}
                  </td>
                  <td>
                    <select
                      value={it.type}
                      onChange={(e) => patch(i, { type: e.target.value as NumType })}
                      className="mb-0.5 block rounded border border-[var(--hairline)] bg-[var(--surface-1)] text-xs"
                    >
                      {(Object.keys(TYPE_LABEL) as NumType[]).map((t) => (
                        <option key={t} value={t}>
                          {TYPE_LABEL[t]}
                        </option>
                      ))}
                    </select>
                    <select
                      value={it.source}
                      onChange={(e) => patch(i, { source: e.target.value as NumSource })}
                      className="block rounded border border-[var(--hairline)] bg-[var(--surface-1)] text-xs"
                    >
                      {(Object.keys(SOURCE_LABEL) as NumSource[]).map((t) => (
                        <option key={t} value={t}>
                          {SOURCE_LABEL[t]}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input
                      value={it.value}
                      onFocus={() => setSel(i)}
                      onChange={(e) => patch(i, { value: e.target.value })}
                      className="num w-36 rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-1 py-0.5 text-sm"
                    />
                  </td>
                  <td className="text-center">
                    <input type="checkbox" checked={it.verified} onChange={(e) => patch(i, { verified: e.target.checked })} aria-label={`項目 ${i + 1} を確認済みにする`} />
                  </td>
                  <td className="whitespace-nowrap text-xs">
                    <button
                      className="ghost !px-1.5 !py-0.5"
                      title="画像上で範囲を引き直す"
                      onClick={(e) => {
                        e.stopPropagation();
                        setSel(i);
                        setDrawMode(true);
                      }}
                    >
                      範囲
                    </button>{" "}
                    <button
                      className="ghost !px-1.5 !py-0.5 text-[var(--diff-bad)]"
                      title="この項目を削除"
                      onClick={(e) => {
                        e.stopPropagation();
                        setItems((xs) => xs.filter((_, k) => k !== i));
                        setSel(null);
                        setDirty(true);
                      }}
                    >
                      ×
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {items.length === 0 && <p className="py-6 text-center text-sm text-[var(--text-secondary)]">数値の項目がありません。「項目を追加」で入力します。</p>}
        </div>
      </div>
    </div>
  );

  function confirmLeave() {
    return window.confirm("保存していない変更があります。破棄して移動しますか？");
  }
}
