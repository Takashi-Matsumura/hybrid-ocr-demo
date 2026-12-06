"use client";

// Numeric ground truth entered by a person from scratch. Deliberately shows no OCR text and
// no Claude draft, so the answer is not anchored on what the methods under test produced.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type NumItem, type NumSource, type NumType, type PageInfo, type PageSummary } from "../../../../lib/api";
import { Crop, scrollToBox } from "../../../crop";

type Box = [number, number, number, number];

const TYPES: [NumType, string][] = [
  ["amount", "金額"],
  ["date", "日付"],
  ["code", "番号・コード"],
  ["count", "件数"],
  ["other", "年度など"],
  ["text", "文字"],
];
const SOURCES: [NumSource, string, string][] = [
  ["printed", "印字", "1"],
  ["handwritten", "手書き", "2"],
  ["stamp", "スタンプ", "3"],
];
const TYPE_LABEL = Object.fromEntries(TYPES) as Record<NumType, string>;
const SOURCE_LABEL = Object.fromEntries(SOURCES.map(([k, l]) => [k, l])) as Record<NumSource, string>;
const ZOOMS = [100, 150, 200, 300];

function guessType(v: string): NumType | null {
  const t = v.normalize("NFKC").trim();
  if (!t) return null;
  if (/[年月日]|令和|平成|^R?\d{1,2}[./]\d{1,2}([./]\d{1,2})?$|^\d{4}[/-]\d{1,2}[/-]\d{1,2}$/i.test(t)) return "date";
  if (/[A-Za-z]|\d-\d/.test(t)) return "code";
  return "amount";
}

export function EntryEditor({ dsId, pageId }: { dsId: number; pageId: number }) {
  const router = useRouter();
  const [page, setPage] = useState<PageInfo | null>(null);
  const [siblings, setSiblings] = useState<PageSummary[]>([]);
  const [items, setItems] = useState<NumItem[]>([]);
  const [done, setDone] = useState(false);
  const [sel, setSel] = useState<number | null>(null);
  const [typeTouched, setTypeTouched] = useState(false);
  const [lastSource, setLastSource] = useState<NumSource>("printed");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [zoom, setZoom] = useState(100);
  const [drag, setDrag] = useState<Box | null>(null);
  const [showRules, setShowRules] = useState(true);
  const svgRef = useRef<SVGSVGElement>(null);
  const paneRef = useRef<HTMLDivElement>(null);
  const valueRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    Promise.all([api.page(pageId), api.humanNumbers(pageId)]).then(
      ([p, n]) => {
        setErr(null);
        setPage(p);
        setItems(n.items);
        setDone(n.done);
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
  useEffect(() => {
    if (sel != null) valueRef.current?.focus();
  }, [sel]);

  const idx = siblings.findIndex((p) => p.id === pageId);
  const prev = idx > 0 ? siblings[idx - 1] : null;
  const next = idx >= 0 && idx < siblings.length - 1 ? siblings[idx + 1] : null;
  const cur = sel != null ? items[sel] : null;

  const patch = (i: number, p: Partial<NumItem>) => {
    setItems((xs) => xs.map((x, k) => (k === i ? { ...x, ...p } : x)));
    setDirty(true);
    setMsg(null);
  };

  const save = useCallback(
    async (opts: { go?: number; done?: boolean } = {}) => {
      const keep = items.filter((x) => x.value.trim() !== "");
      const d = opts.done ?? done;
      setBusy(true);
      try {
        await api.putHumanNumbers(pageId, keep, d);
        setDirty(false);
        if (opts.go != null) {
          router.push(`/gt/${dsId}/${opts.go}/entry`);
          return;
        }
        load();
        setMsg(`保存しました（${keep.length} 項目${d ? "、入力完了" : ""}）`);
      } catch (e) {
        setErr((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [items, done, pageId, dsId, router, load],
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

  function newItem(bbox: number[] | null) {
    // an item still empty when the next one starts is dropped
    const base = items.filter((x, k) => !(k === sel && !x.value.trim()));
    const used = new Set(base.map((x) => x.id));
    let n = base.length + 1;
    while (used.has(`h${n}`)) n++;
    const it: NumItem = { id: `h${n}`, type: "amount", field: "", value: "", source: lastSource, note: "", bbox, verified: false };
    setItems([...base, it]);
    setSel(base.length);
    setTypeTouched(false);
    setDirty(true);
    setMsg(null);
  }

  function finishItem() {
    // drop an item left empty, then wait for the next box
    if (sel != null && items[sel] && !items[sel].value.trim()) {
      setItems((xs) => xs.filter((_, k) => k !== sel));
    }
    setSel(null);
  }

  function remove(i: number) {
    setItems((xs) => xs.filter((_, k) => k !== i));
    setSel(null);
    setDirty(true);
  }

  function toImage(e: React.PointerEvent): [number, number] {
    const r = svgRef.current!.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * page!.width;
    const y = ((e.clientY - r.top) / r.height) * page!.height;
    return [Math.max(0, Math.min(page!.width, x)), Math.max(0, Math.min(page!.height, y))];
  }
  function onDown(e: React.PointerEvent) {
    if (e.button !== 0) return;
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
    if (!drag) return;
    // the end point comes from this event: the last pointermove may not have re-rendered yet
    const [ex, ey] = toImage(e);
    const b = [Math.min(drag[0], ex), Math.min(drag[1], ey), Math.max(drag[0], ex), Math.max(drag[1], ey)];
    setDrag(null);
    const box = b.map((v) => Math.round(v * 10) / 10);
    if (b[2] - b[0] < 3 || b[3] - b[1] < 3) {
      // a click: select the smallest box under the pointer, or deselect
      const hit = items
        .map((it, i) => ({ it, i }))
        .filter(({ it }) => it.bbox && b[0] >= it.bbox[0] && b[0] <= it.bbox[2] && b[1] >= it.bbox[1] && b[1] <= it.bbox[3])
        .sort((p, q) => (p.it.bbox![2] - p.it.bbox![0]) * (p.it.bbox![3] - p.it.bbox![1]) - (q.it.bbox![2] - q.it.bbox![0]) * (q.it.bbox![3] - q.it.bbox![1]))[0];
      if (hit) {
        setSel(hit.i);
        setTypeTouched(true);
      } else finishItem();
      return;
    }
    // a drag: re-box the selected item that has no box yet, else start a new item
    if (sel != null && items[sel] && !items[sel].bbox) patch(sel, { bbox: box });
    else newItem(box);
  }

  function onValueKey(e: React.KeyboardEvent<HTMLInputElement>) {
    if (sel == null) return;
    // Enter / Escape while an IME is composing confirm or cancel the conversion, not the item
    // (keyCode 229 covers Safari, which fires keydown after compositionend)
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") {
      e.preventDefault();
      finishItem();
    } else if (e.key === "Escape") {
      e.preventDefault();
      finishItem();
    } else if (e.altKey && ["1", "2", "3"].includes(e.code.replace("Digit", ""))) {
      e.preventDefault();
      const s = SOURCES[Number(e.code.replace("Digit", "")) - 1][0];
      patch(sel, { source: s });
      setLastSource(s);
    }
  }

  if (err && !page) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!page) return <p className="text-sm">読み込み中…</p>;
  const stroke = Math.max(1.5, page.width / 400);
  const fontSize = Math.max(10, page.width / 45);
  const nDone = siblings.filter((p) => p.hnum_done).length;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-4">
        <Link href={`/gt/${dsId}`} className="text-sm underline">
          ← ページ一覧
        </Link>
        <h1 className="text-xl font-semibold">
          {page.page_key} の数値を入力
          <span className="ml-2 text-sm font-normal text-[var(--text-secondary)]">
            {items.length} 項目{idx >= 0 && ` · ${idx + 1} / ${siblings.length} ページ`} · 入力完了 {nDone} ページ
          </span>
        </h1>
        <div className="ml-auto flex items-center gap-2">
          {prev && (
            <Link className="ghost" href={`/gt/${dsId}/${prev.id}/entry`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              ← 前
            </Link>
          )}
          {next && (
            <Link className="ghost" href={`/gt/${dsId}/${next.id}/entry`} onClick={(e) => dirty && !confirmLeave() && e.preventDefault()}>
              次 →
            </Link>
          )}
        </div>
      </div>

      <div className="card flex flex-wrap items-center gap-3 py-2">
        <span className="text-sm">
          画像の上で数値を<strong>ドラッグで囲む</strong> → 値を入力 → <kbd>Enter</kbd> で次へ
        </span>
        <button className="ghost !py-0.5 text-xs" onClick={() => newItem(null)}>
          囲まずに追加
        </button>
        <button className="ghost !py-0.5 text-xs" onClick={() => setShowRules((v) => !v)}>
          {showRules ? "入力のルールを隠す" : "入力のルール"}
        </button>
        <div className="ml-auto flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-sm">
            <input
              type="checkbox"
              checked={done}
              onChange={(e) => {
                setDone(e.target.checked);
                setDirty(true);
              }}
            />
            このページは入力完了
          </label>
          {dirty && <span className="text-xs text-[var(--prov-human)]">未保存</span>}
          <button className="primary" disabled={!dirty || busy} onClick={() => save()}>
            {busy ? "保存中…" : "保存（⌘S）"}
          </button>
          {next && (
            <button className="ghost" disabled={busy} onClick={() => (dirty ? save({ go: next.id }) : router.push(`/gt/${dsId}/${next.id}/entry`))}>
              {dirty ? "保存して次へ" : "次へ"}
            </button>
          )}
        </div>
      </div>
      {showRules && (
        <div className="card py-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          <ul className="list-disc pl-5">
            <li>
              帳票に<strong>書かれたデータの値</strong>はすべて入力します（金額・日付・番号・件数・年度、口座番号、スタンプの日付や記号など）。手書き・印字・スタンプを問いません
            </li>
            <li>入力しないもの: 様式の項目番号（01, 02 …）、法令の条番号、ページ番号（「3-1」など）、様式に印刷された定型文の中の番号（納付場所の郵便番号など）、塗りつぶし部分</li>
            <li>値は書かれたとおりに入力します。カンマ・年月日・¥・円は付けても付けなくても構いません（採点では無視します）</li>
            <li>同じ値が別の欄にもあれば、欄ごとに 1 項目ずつ入力します。1 桁ずつ枡目に書かれた金額は、全体を 1 つの値として囲みます</li>
            <li>読みにくい桁は、いちばん確からしい値を入れ、メモに「先頭は 7 か 1」のように書きます</li>
          </ul>
        </div>
      )}
      {msg && <p className="text-sm text-[var(--text-secondary)]">{msg}</p>}
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(320px,2fr)]">
        <div className="card self-start p-2">
          <div className="mb-1 flex items-center gap-1 text-xs">
            <span className="text-[var(--text-secondary)]">拡大</span>
            {ZOOMS.map((z) => (
              <button key={z} className={z === zoom ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"} onClick={() => setZoom(z)}>
                {z}%
              </button>
            ))}
            <span className="ml-auto text-[var(--text-secondary)]">枠: 青 = 入力済み、橙 = 選択中</span>
          </div>
          <div ref={paneRef} className="max-h-[78vh] overflow-auto">
            <div className="relative" style={{ width: `${zoom}%` }}>
              {/* eslint-disable-next-line @next/next/no-img-element -- local worker image, dimensions known */}
              <img src={api.imageUrl(page.id)} alt={page.page_key} className="block w-full select-none" draggable={false} />
              <svg
                ref={svgRef}
                viewBox={`0 0 ${page.width} ${page.height}`}
                className="absolute inset-0 h-full w-full cursor-crosshair touch-none"
                onPointerDown={onDown}
                onPointerMove={onMove}
                onPointerUp={onUp}
              >
                {items.map((it, i) =>
                  it.bbox ? (
                    <g key={it.id} pointerEvents="none">
                      <rect
                        x={it.bbox[0]}
                        y={it.bbox[1]}
                        width={it.bbox[2] - it.bbox[0]}
                        height={it.bbox[3] - it.bbox[1]}
                        fill={sel === i ? "var(--prov-consensus)" : "var(--prov-ocr)"}
                        fillOpacity={0.12}
                        stroke={sel === i ? "var(--prov-consensus)" : "var(--prov-ocr)"}
                        strokeWidth={sel === i ? stroke * 2 : stroke}
                      />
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
        </div>

        <div className="flex flex-col gap-3 self-start">
          <div className="card p-3">
            {cur && sel != null ? (
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
                  <span>項目 {sel + 1}</span>
                  <button className="text-[var(--diff-bad)] underline" onClick={() => remove(sel)}>
                    この項目を削除
                  </button>
                </div>
                <div className="flex h-[140px] items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
                  {cur.bbox ? (
                    <Crop pageId={page.id} page={page} bbox={cur.bbox} maxH={136} />
                  ) : (
                    <span className="text-xs text-[var(--text-secondary)]">画像の上でドラッグすると範囲を付けられます（任意）</span>
                  )}
                </div>
                <label className="text-xs text-[var(--text-secondary)]">
                  値
                  <input
                    ref={valueRef}
                    value={cur.value}
                    onKeyDown={onValueKey}
                    onChange={(e) => {
                      const v = e.target.value;
                      const g = typeTouched ? null : guessType(v);
                      patch(sel, g ? { value: v, type: g } : { value: v });
                    }}
                    className="num mt-0.5 block w-full rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1.5 text-lg text-[var(--text-primary)]"
                    placeholder="例: 34,500 / 令和7年1月15日 / 00000-0-000000"
                  />
                </label>
                <div className="flex flex-wrap items-center gap-1 text-xs">
                  <span className="w-14 text-[var(--text-secondary)]">種類</span>
                  {TYPES.map(([k, l]) => (
                    <button
                      key={k}
                      className={cur.type === k ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"}
                      onClick={() => {
                        patch(sel, { type: k });
                        setTypeTouched(true);
                        valueRef.current?.focus();
                      }}
                    >
                      {l}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap items-center gap-1 text-xs">
                  <span className="w-14 text-[var(--text-secondary)]">書かれ方</span>
                  {SOURCES.map(([k, l, key]) => (
                    <button
                      key={k}
                      title={`⌥${key}`}
                      className={cur.source === k ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"}
                      onClick={() => {
                        patch(sel, { source: k });
                        setLastSource(k);
                        valueRef.current?.focus();
                      }}
                    >
                      {l}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-2 text-xs text-[var(--text-secondary)]">
                  <label>
                    欄の名前（任意）
                    <input
                      value={cur.field}
                      onKeyDown={onValueKey}
                      onChange={(e) => patch(sel, { field: e.target.value })}
                      className="mt-0.5 block w-full rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-1.5 py-1 text-[var(--text-primary)]"
                      placeholder="例: 合計"
                    />
                  </label>
                  <label>
                    メモ（任意）
                    <input
                      value={cur.note}
                      onKeyDown={onValueKey}
                      onChange={(e) => patch(sel, { note: e.target.value })}
                      className="mt-0.5 block w-full rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-1.5 py-1 text-[var(--text-primary)]"
                      placeholder="例: 先頭は 7 か 1"
                    />
                  </label>
                </div>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  <kbd>Enter</kbd> 確定して次の数値へ · <kbd>⌥1</kbd>〜<kbd>⌥3</kbd> 書かれ方 · 種類は値から自動で選びます（ボタンで変更可）
                </p>
              </div>
            ) : (
              <p className="py-8 text-center text-sm text-[var(--text-secondary)]">画像の上で数値をドラッグで囲んでください。枠をクリックすると、その項目を直せます。</p>
            )}
          </div>

          <div className="card max-h-[48vh] overflow-auto p-2">
            <table className="data">
              <thead>
                <tr>
                  <th>#</th>
                  <th>画像</th>
                  <th>値</th>
                  <th>種類 / 書かれ方</th>
                </tr>
              </thead>
              <tbody>
                {items.map((it, i) => (
                  <tr
                    key={it.id}
                    className={`cursor-pointer ${sel === i ? "bg-[var(--diff-good-bg)]" : ""}`}
                    onClick={() => {
                      setSel(i);
                      setTypeTouched(true);
                      scrollToBox(paneRef.current, page, it.bbox);
                    }}
                  >
                    <td className="num text-xs text-[var(--text-secondary)]">{i + 1}</td>
                    <td className="w-[120px]">
                      <div className="flex h-8 w-[120px] items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
                        {it.bbox ? <Crop pageId={page.id} page={page} bbox={it.bbox} maxH={30} /> : <span className="text-[10px] text-[var(--text-secondary)]">範囲なし</span>}
                      </div>
                    </td>
                    <td className="num text-sm">
                      {it.value || <span className="text-[var(--diff-bad)]">（未入力）</span>}
                      {it.note && <div className="text-[10px] text-[var(--prov-human)]">{it.note}</div>}
                    </td>
                    <td className="text-xs">
                      {TYPE_LABEL[it.type]} / {SOURCE_LABEL[it.source]}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 && <p className="py-4 text-center text-xs text-[var(--text-secondary)]">まだ項目がありません</p>}
          </div>
        </div>
      </div>
    </div>
  );

  function confirmLeave() {
    return window.confirm("保存していない変更があります。破棄して移動しますか？");
  }
}
