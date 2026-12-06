"use client";

// Form template analysis: a person boxes the numeric fields on a sample page, and each box is
// read by the VLM right away, to see whether field-by-field extraction works for this form.

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type FormTemplate,
  type EraDefault,
  type FieldType,
  type NumSource,
  type PageInfo,
  type ParsedDate,
  type TemplateField,
  type VlmModel,
} from "../../lib/api";
import { Crop, scrollToBox } from "../../gt/crop";

type Box = [number, number, number, number];

const TYPES: [FieldType, string][] = [
  ["amount", "金額"],
  ["date", "日付"],
  ["code", "番号・コード"],
  ["count", "件数"],
  ["other", "その他の数値"],
  ["text", "文字"],
  ["choice", "選択（丸囲み）"],
];
const SOURCES: [NumSource, string][] = [
  ["printed", "印字"],
  ["handwritten", "手書き"],
  ["stamp", "スタンプ"],
];
const MODELS: [VlmModel, string][] = [
  ["qwen3-vl-8b", "Qwen3-VL-8B"],
  ["gemma-4-12b", "Gemma-4-12B"],
  ["glm-ocr", "GLM-OCR"],
];
const ERA_DEFAULTS: EraDefault[] = ["令和", "平成", "昭和", "西暦"];
const TYPE_LABEL = Object.fromEntries(TYPES) as Record<FieldType, string>;
const SOURCE_LABEL = Object.fromEntries(SOURCES) as Record<NumSource, string>;
const ZOOMS = [100, 150, 200, 300];

export function TemplateEditor({ id }: { id: number }) {
  const [tpl, setTpl] = useState<FormTemplate | null>(null);
  const [page, setPage] = useState<PageInfo | null>(null);
  const [name, setName] = useState("");
  const [fields, setFields] = useState<TemplateField[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [model, setModel] = useState<VlmModel>("qwen3-vl-8b");
  const [lastType, setLastType] = useState<FieldType>("amount");
  const [lastSource, setLastSource] = useState<NumSource>("printed");
  const [reading, setReading] = useState<Set<string>>(new Set());
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [gtMsg, setGtMsg] = useState<string | null>(null);
  const [removed, setRemoved] = useState<{ field: TemplateField; index: number } | null>(null);
  const [view, setView] = useState<"judge" | "saved">("judge");
  const [savedVersion, setSavedVersion] = useState(0); // bumps after each write, so the JSON view refetches
  const [err, setErr] = useState<string | null>(null);
  const [zoom, setZoom] = useState(100);
  const [drag, setDrag] = useState<Box | null>(null);
  const [hasHuman, setHasHuman] = useState(0);
  const svgRef = useRef<SVGSVGElement>(null);
  const paneRef = useRef<HTMLDivElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    api.template(id).then(
      (t) => {
        setTpl(t);
        setName(t.name);
        setFields(t.fields);
        api.page(t.ref_page_id).then(setPage, (e: Error) => setErr(e.message));
        api.humanNumbers(t.ref_page_id).then(
          // only items typed in on the GT screen: items this screen saved there (tpl<id>-…) are its own fields
          (h) => setHasHuman(h.items.filter((x) => x.bbox && !x.id.startsWith("tpl")).length),
          () => {},
        );
      },
      (e: Error) => setErr(e.message),
    );
  }, [id]);
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  const patch = useCallback((fid: string, p: Partial<TemplateField>) => {
    setFields((xs) => xs.map((x) => (x.id === fid ? { ...x, ...p } : x)));
    setDirty(true);
    setMsg(null);
  }, []);

  // reads run one at a time (the VLM serves one request at a time anyway)
  // auto: the VLM also proposes the label, kind and source, which fill the field provisionally
  const read = useCallback(
    (f: TemplateField, auto = false) => {
      if (!tpl) return;
      setReading((s) => new Set(s).add(f.id));
      queue.current = queue.current.then(async () => {
        try {
          const r = await api.extractField(tpl.ref_page_id, model, f, auto);
          const last = {
            value: r.value,
            model: r.model,
            latency_ms: r.latency_ms,
            ok: null,
            auto: r.auto,
            label: r.label,
            kind: r.kind,
            source: r.source,
            date: r.date,
            struck: r.struck ?? "",
          };
          setFields((xs) =>
            xs.map((x) =>
              x.id !== f.id
                ? x
                : auto
                  ? {
                      ...x,
                      name: x.name || r.label || "",
                      type: x.type === "choice" && x.options?.length ? "choice" : (r.kind ?? x.type),
                      source: r.source ?? x.source,
                      options: x.options?.length ? x.options : r.options?.length ? r.options : x.options,
                      last,
                    }
                  : { ...x, options: x.options?.length ? x.options : r.options?.length ? r.options : x.options, last },
            ),
          );
          setDirty(true);
        } catch (e) {
          setErr((e as Error).message);
        } finally {
          setReading((s) => {
            const n = new Set(s);
            n.delete(f.id);
            return n;
          });
        }
      });
    },
    [tpl, model],
  );

  const save = useCallback(async () => {
    if (!tpl) return;
    setBusy(true);
    try {
      const r = await api.updateTemplate(tpl.id, name, tpl.ref_page_id, fields);
      setDirty(false);
      setSavedVersion((v) => v + 1);
      setMsg(`保存しました（${fields.length} 欄）`);
      const g = r.gt;
      setGtMsg(
        `${tpl.page_key} の正解: ${g.added} 欄を登録` +
          (g.kept ? `（正解の作成で手入力した ${g.kept} 項目はそのまま）` : "") +
          (g.not_ok ? `。未判定か、× で正しい値が未入力の ${g.not_ok} 欄は入っていません` : ""),
      );
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [tpl, name, fields]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (!busy) void save();
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [busy, save]);

  function newField(bbox: number[]) {
    const used = new Set(fields.map((x) => x.id));
    let n = fields.length + 1;
    while (used.has(`f${n}`)) n++;
    const f: TemplateField = { id: `f${n}`, name: "", type: lastType, source: lastSource, bbox, last: null };
    setFields((xs) => [...xs, f]);
    setSel(f.id);
    setDirty(true);
    read(f, true);
  }

  async function setEra(f: TemplateField, era: EraDefault) {
    patch(f.id, { era_default: era });
    if (!f.last?.value) return;
    try {
      const date = await api.parseDate(f.last.value, era);
      setFields((xs) => xs.map((x) => (x.id === f.id && x.last ? { ...x, last: { ...x.last, date } } : x)));
    } catch (e) {
      setErr((e as Error).message);
    }
  }

  // one click removes a field; the last removal can be undone until the next one
  function removeField(id: string) {
    const index = fields.findIndex((x) => x.id === id);
    if (index < 0) return;
    setRemoved({ field: fields[index], index });
    setFields((xs) => xs.filter((x) => x.id !== id));
    if (sel === id) setSel(null);
    setDirty(true);
  }
  function undoRemove() {
    if (!removed) return;
    const { field, index } = removed;
    setFields((xs) => [...xs.slice(0, index), field, ...xs.slice(index)]);
    setRemoved(null);
    setDirty(true);
  }

  async function importHuman() {
    if (!tpl) return;
    const h = await api.humanNumbers(tpl.ref_page_id);
    const add = h.items
      .filter((x) => x.bbox && !x.id.startsWith("tpl"))
      .map((x, i) => ({ id: `h${i + 1}`, name: x.field, type: x.type, source: x.source, bbox: x.bbox!, last: null }));
    const have = new Set(fields.map((f) => f.id));
    setFields((xs) => [...xs, ...add.filter((f) => !have.has(f.id))]);
    setDirty(true);
    setMsg(`正解の入力から ${add.length} 欄を取り込みました。「すべて読み取る」で VLM に読ませます`);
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
    if (b[2] - b[0] < 3 || b[3] - b[1] < 3) {
      const hit = fields
        .filter((f) => b[0] >= f.bbox[0] && b[0] <= f.bbox[2] && b[1] >= f.bbox[1] && b[1] <= f.bbox[3])
        .sort(
          (p, q) =>
            (p.bbox[2] - p.bbox[0]) * (p.bbox[3] - p.bbox[1]) - (q.bbox[2] - q.bbox[0]) * (q.bbox[3] - q.bbox[1]),
        )[0];
      setSel(hit ? hit.id : null);
      return;
    }
    newField(b.map((v) => Math.round(v * 10) / 10));
  }

  function onNameKey(e: React.KeyboardEvent<HTMLInputElement>, f: TemplateField) {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return; // IME conversion
    if (e.key === "Enter") {
      e.preventDefault();
      read({ ...f, name: e.currentTarget.value }); // the field name goes into the prompt
      setSel(null);
    }
  }

  if (err && !tpl) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!tpl || !page) return <p className="text-sm">読み込み中…</p>;
  const stroke = Math.max(1.5, page.width / 400);
  const fontSize = Math.max(10, page.width / 45);
  const cur = fields.find((f) => f.id === sel) ?? null;
  const curIdx = cur ? fields.indexOf(cur) : -1;
  const judged = fields.filter((f) => f.last && f.last.ok != null);
  const nOk = judged.filter((f) => f.last!.ok).length;
  // fields that go into the GT: ○ with a value, or × with the correct value typed in
  const nGt = fields.filter((f) =>
    f.last?.ok === true ? !!f.last.value.trim() : f.last?.ok === false ? !!f.last.fix?.trim() : false,
  ).length;
  const nRead = fields.filter((f) => f.last).length;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/templates" className="text-sm underline">
          ← テンプレート一覧
        </Link>
        <input
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setDirty(true);
          }}
          className="w-72 rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1 text-lg font-semibold"
          aria-label="テンプレートの名前"
        />
        <span className="text-sm text-[var(--text-secondary)]">
          見本 {tpl.page_key} · {fields.length} 欄 · 読み取り {nRead} · 判定 {judged.length}（正しい {nOk} / 誤り{" "}
          {judged.length - nOk}）
        </span>
      </div>

      <div className="card flex flex-col gap-2 py-2">
        <p className="text-xs text-[var(--text-secondary)]">
          使い方: 読み取りたい欄（数値・日付・スタンプなど）を
          <strong className="text-[var(--text-primary)]">ドラッグで囲む</strong> → VLM が値と欄の名前・種類を推定 →
          一覧で ○ / × を付ける（× は正しい値を入力）→ 保存すると、判定した欄がこのページの正解に入る
        </p>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="読み取り">
            <span className="text-[11px] font-semibold text-[var(--text-secondary)]">読み取り</span>
            <label className="flex items-center gap-1 text-xs">
              モデル
              <select
                value={model}
                onChange={(e) => setModel(e.target.value as VlmModel)}
                className="rounded border border-[var(--hairline)] bg-[var(--surface-1)] py-1"
              >
                {MODELS.map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <ReadAllMenu
              disabled={fields.length === 0 || reading.size > 0}
              onFixed={() => fields.forEach((f) => read(f))}
              onAuto={() => fields.forEach((f) => read(f, true))}
            />
            {reading.size > 0 && (
              <span className="text-xs text-[var(--prov-human)]">読み取り中 {reading.size} 欄…</span>
            )}
          </div>

          <div
            className="ml-auto flex flex-wrap items-center gap-2 border-l border-[var(--hairline)] pl-6"
            role="group"
            aria-label="データ"
          >
            <span className="text-[11px] font-semibold text-[var(--text-secondary)]">データ</span>
            {hasHuman > 0 && fields.length === 0 && (
              <button
                className="secondary"
                onClick={importHuman}
                title="「正解の作成」で手入力した正解の枠と欄の名前から、テンプレートの欄を作る（欄がまだ無いときだけ）"
              >
                手入力した正解から欄を作る（{hasHuman}）
              </button>
            )}
            <button
              className="primary"
              disabled={busy}
              onClick={save}
              title={`テンプレートを保存し、判定した ${nGt} 欄（○ は VLM の読み、× は入力した正しい値）をこのページの正解に入れる。前回この画面から入れた分は置き換え、「正解の作成」で手入力した分はそのまま`}
            >
              {busy ? "保存中…" : `保存（⌘S）· 正解 ${nGt} 欄`}
            </button>
            {dirty ? (
              <span className="text-xs text-[var(--prov-human)]">未保存</span>
            ) : (
              msg && <span className="text-xs text-[var(--text-secondary)]">{msg}</span>
            )}
          </div>
        </div>
      </div>
      {gtMsg && (
        <p className="text-sm text-[var(--prov-vlm)]">
          {gtMsg}。{" "}
          <Link href={`/gt/${tpl.dataset_id}/${tpl.ref_page_id}/entry`} className="underline">
            数値の入力画面で確かめる
          </Link>
        </p>
      )}
      {err && (
        <p className="text-sm text-[var(--diff-bad)]">
          {err}{" "}
          <button className="underline" onClick={() => setErr(null)}>
            閉じる
          </button>
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(360px,2fr)]">
        <div className="card self-start p-2">
          <div className="mb-1 flex items-center gap-1 text-xs">
            <span className="text-[var(--text-secondary)]">拡大</span>
            {ZOOMS.map((z) => (
              <button
                key={z}
                className={z === zoom ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"}
                onClick={() => setZoom(z)}
              >
                {z}%
              </button>
            ))}
            <span className="ml-auto text-[var(--text-secondary)]">
              枠: 青 = 未判定、緑 = 正しい、赤 = 誤り、橙 = 選択中
            </span>
          </div>
          <div ref={paneRef} className="max-h-[78vh] overflow-auto">
            <div className="relative" style={{ width: `${zoom}%` }}>
              {/* eslint-disable-next-line @next/next/no-img-element -- local worker image, dimensions known */}
              <img
                src={api.imageUrl(page.id)}
                alt={page.page_key}
                className="block w-full select-none"
                draggable={false}
              />
              <svg
                ref={svgRef}
                viewBox={`0 0 ${page.width} ${page.height}`}
                className="absolute inset-0 h-full w-full cursor-crosshair touch-none"
                onPointerDown={onDown}
                onPointerMove={onMove}
                onPointerUp={onUp}
              >
                {fields.map((f, i) => {
                  const color =
                    sel === f.id
                      ? "var(--prov-consensus)"
                      : f.last?.ok === true
                        ? "var(--prov-vlm)"
                        : f.last?.ok === false
                          ? "var(--diff-bad)"
                          : "var(--prov-ocr)";
                  return (
                    <g key={f.id} pointerEvents="none">
                      <rect
                        x={f.bbox[0]}
                        y={f.bbox[1]}
                        width={f.bbox[2] - f.bbox[0]}
                        height={f.bbox[3] - f.bbox[1]}
                        fill={color}
                        fillOpacity={0.12}
                        stroke={color}
                        strokeWidth={sel === f.id ? stroke * 2 : stroke}
                      />
                      <text
                        x={f.bbox[0]}
                        y={f.bbox[1] - stroke}
                        fontSize={fontSize}
                        fill={color}
                        style={{ paintOrder: "stroke", stroke: "white", strokeWidth: fontSize / 5 }}
                      >
                        {i + 1}
                      </text>
                    </g>
                  );
                })}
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
          <div className="flex gap-1" role="tablist" aria-label="右側の表示">
            {(
              [
                ["judge", "判定"],
                ["saved", "保存データ"],
              ] as const
            ).map(([k, l]) => (
              <button
                key={k}
                role="tab"
                aria-selected={view === k}
                className={view === k ? "primary !py-1 text-sm" : "ghost !py-1 text-sm"}
                onClick={() => setView(k)}
              >
                {l}
              </button>
            ))}
          </div>
          {view === "saved" ? (
            <SavedJson tpl={tpl} version={savedVersion} />
          ) : (
            <>
              {cur && (
                <div className="card p-3">
                  {cur ? (
                    <div className="flex flex-col gap-2">
                      <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
                        <span>欄 {curIdx + 1}</span>
                        <button className="text-[var(--diff-bad)] underline" onClick={() => removeField(cur.id)}>
                          この欄を削除
                        </button>
                      </div>
                      <div className="flex h-[130px] items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
                        <Crop pageId={page.id} page={page} bbox={cur.bbox} maxH={126} />
                      </div>
                      <ReadResult
                        f={cur}
                        reading={reading.has(cur.id)}
                        onJudge={(ok) => patch(cur.id, { last: { ...cur.last!, ok } })}
                        onFix={(fix) => patch(cur.id, { last: { ...cur.last!, fix } })}
                      />
                      <label className="text-xs text-[var(--text-secondary)]">
                        欄の名前
                        <input
                          ref={nameRef}
                          value={cur.name}
                          onKeyDown={(e) => onNameKey(e, cur)}
                          onChange={(e) => patch(cur.id, { name: e.target.value })}
                          className="mt-0.5 block w-full rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1 text-sm text-[var(--text-primary)]"
                          placeholder="例: 合計額、納期限、領収日付印"
                        />
                      </label>
                      <div className="flex flex-wrap items-center gap-1 text-xs">
                        <span className="w-14 text-[var(--text-secondary)]">種類</span>
                        {TYPES.map(([k, l]) => (
                          <button
                            key={k}
                            className={cur.type === k ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"}
                            onClick={() => {
                              patch(cur.id, { type: k });
                              setLastType(k);
                            }}
                          >
                            {l}
                          </button>
                        ))}
                      </div>
                      {cur.type === "date" && (
                        <div className="flex flex-wrap items-center gap-1 text-xs">
                          <span className="text-[var(--text-secondary)]">元号が書かれていない年</span>
                          {ERA_DEFAULTS.map((e) => (
                            <button
                              key={e}
                              className={
                                (cur.era_default ?? "令和") === e ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"
                              }
                              onClick={() => setEra(cur, e)}
                              title={
                                e === "西暦"
                                  ? "「25.3.1」のような 2 桁の年を 2025 年と読む"
                                  : `「5.6.28」のような元号のない年を${e}として読む`
                              }
                            >
                              {e === "西暦" ? "西暦（下 2 桁）" : e}
                            </button>
                          ))}
                        </div>
                      )}
                      {cur.type === "choice" && (
                        <OptionsInput
                          key={cur.id}
                          options={cur.options ?? []}
                          onChange={(options) => patch(cur.id, { options })}
                          onEnter={(options) => read({ ...cur, options })}
                        />
                      )}
                      <div className="flex flex-wrap items-center gap-1 text-xs">
                        <span className="w-14 text-[var(--text-secondary)]">書かれ方</span>
                        {SOURCES.map(([k, l]) => (
                          <button
                            key={k}
                            className={cur.source === k ? "primary !px-2 !py-0.5" : "ghost !px-2 !py-0.5"}
                            onClick={() => {
                              patch(cur.id, { source: k });
                              setLastSource(k);
                            }}
                          >
                            {l}
                          </button>
                        ))}
                      </div>
                      <div className="flex gap-2">
                        <button className="ghost text-xs" disabled={reading.has(cur.id)} onClick={() => read(cur)}>
                          この設定で読み直す
                        </button>
                        <button
                          className="ghost text-xs"
                          disabled={reading.has(cur.id)}
                          onClick={() => read(cur, true)}
                          title="名前が空なら推定した名前を入れ、種類と書かれ方は推定で置き換える"
                        >
                          自動判定で読み直す
                        </button>
                      </div>
                      {cur.last?.auto && (
                        <p className="text-[11px] text-[var(--text-secondary)]">
                          VLM の推定: 欄の名前「{cur.last.label || "—"}」·{" "}
                          {cur.last.kind ? TYPE_LABEL[cur.last.kind] : "—"} ·{" "}
                          {cur.last.source ? SOURCE_LABEL[cur.last.source] : "—"}
                        </p>
                      )}
                    </div>
                  ) : null}
                </div>
              )}

              <div className="card max-h-[50vh] overflow-auto p-2">
                {removed && (
                  <p className="flex items-center gap-2 sticky top-0 z-10 bg-[var(--diff-good-bg)] rounded px-2 py-1.5 text-xs text-[var(--text-secondary)]">
                    「{removed.field.name || "名前なし"}」の欄を削除しました
                    <button className="underline" onClick={undoRemove}>
                      元に戻す
                    </button>
                  </p>
                )}
                <table className="data">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>画像</th>
                      <th>欄 / 種類</th>
                      <th>VLM の読み取り</th>
                      <th>判定</th>
                      <th>
                        <span className="sr-only">削除</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {fields.map((f, i) => (
                      <tr
                        key={f.id}
                        className={`cursor-pointer ${sel === f.id ? "bg-[var(--diff-good-bg)]" : ""}`}
                        onClick={() => {
                          setSel(f.id);
                          scrollToBox(paneRef.current, page, f.bbox);
                        }}
                      >
                        <td className="num text-xs text-[var(--text-secondary)]">{i + 1}</td>
                        <td className="w-[110px]">
                          <div className="flex h-8 w-[110px] items-center justify-center overflow-hidden rounded border border-[var(--hairline)] bg-white">
                            <Crop pageId={page.id} page={page} bbox={f.bbox} maxH={30} />
                          </div>
                        </td>
                        <td className="text-xs">
                          {f.name || <span className="text-[var(--text-secondary)]">（名前なし）</span>}
                          {f.last?.auto && f.name && f.name === f.last.label && (
                            <span
                              className="ml-1 rounded bg-[var(--surface-1)] px-1 text-[9px] text-[var(--prov-human)]"
                              title="VLM が推定した名前（未修正）"
                            >
                              推定
                            </span>
                          )}
                          <div className="text-[10px] text-[var(--text-secondary)]">
                            {TYPE_LABEL[f.type]} / {SOURCE_LABEL[f.source]}
                          </div>
                        </td>
                        <td className="num text-sm">
                          {reading.has(f.id) ? (
                            <span className="text-xs text-[var(--prov-human)]">読み取り中…</span>
                          ) : f.last ? (
                            <>
                              {f.last.value || <span className="text-xs text-[var(--text-secondary)]">（空）</span>}
                              {f.type === "date" && f.last.value && <DateLine d={f.last.date} compact />}
                              {f.last.struck && <StruckLine text={f.last.struck} compact />}
                              {f.last.ok === false && (
                                <div className="text-[10px] text-[var(--text-secondary)]">
                                  正しい値:{" "}
                                  {f.last.fix?.trim() || <span className="text-[var(--diff-bad)]">未入力</span>}
                                </div>
                              )}
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="whitespace-nowrap text-xs" onClick={(e) => e.stopPropagation()}>
                          {f.last && !reading.has(f.id) && (
                            <>
                              <button
                                className={f.last.ok === true ? "primary !px-1.5 !py-0.5" : "ghost !px-1.5 !py-0.5"}
                                onClick={() =>
                                  patch(f.id, { last: { ...f.last!, ok: f.last!.ok === true ? null : true } })
                                }
                                aria-label={`欄 ${i + 1} の読み取りは正しい`}
                              >
                                ○
                              </button>{" "}
                              <button
                                className={f.last.ok === false ? "primary !px-1.5 !py-0.5" : "ghost !px-1.5 !py-0.5"}
                                onClick={() =>
                                  patch(f.id, { last: { ...f.last!, ok: f.last!.ok === false ? null : false } })
                                }
                                aria-label={`欄 ${i + 1} の読み取りは誤り`}
                              >
                                ×
                              </button>
                            </>
                          )}
                        </td>
                        <td className="w-8 text-center" onClick={(e) => e.stopPropagation()}>
                          <button
                            className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--surface-1)] hover:text-[var(--diff-bad)]"
                            onClick={() => removeField(f.id)}
                            aria-label={`欄 ${i + 1}（${f.name || "名前なし"}）を削除`}
                            title="この欄を削除"
                          >
                            <TrashIcon />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {fields.length === 0 && (
                  <p className="py-4 text-center text-xs text-[var(--text-secondary)]">まだ欄がありません</p>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function ReadResult({
  f,
  reading,
  onJudge,
  onFix,
}: {
  f: TemplateField;
  reading: boolean;
  onJudge: (ok: boolean | null) => void;
  onFix: (fix: string) => void;
}) {
  if (reading)
    return (
      <div className="rounded bg-[var(--surface-1)] px-3 py-2 text-sm text-[var(--prov-human)]">VLM が読み取り中…</div>
    );
  if (!f.last)
    return (
      <div className="rounded bg-[var(--surface-1)] px-3 py-2 text-sm text-[var(--text-secondary)]">
        まだ読み取っていません
      </div>
    );
  return (
    <div className="flex flex-col gap-2 rounded bg-[var(--surface-1)] px-3 py-2">
      <div className="flex items-center gap-3">
        <div className="flex-1">
          <div className="text-[10px] text-[var(--text-secondary)]">
            VLM の読み取り（{f.last.model}、{(f.last.latency_ms / 1000).toFixed(1)} 秒）
          </div>
          <div className="num text-xl">
            {f.last.value || <span className="text-sm text-[var(--text-secondary)]">（空）</span>}
          </div>
          {f.type === "date" && f.last.value && <DateLine d={f.last.date} />}
          {f.last.struck && <StruckLine text={f.last.struck} />}
        </div>
        <button
          className={f.last.ok === true ? "primary" : "ghost"}
          onClick={() => onJudge(f.last!.ok === true ? null : true)}
        >
          ○ 正しい
        </button>
        <button
          className={f.last.ok === false ? "primary" : "ghost"}
          onClick={() => onJudge(f.last!.ok === false ? null : false)}
        >
          × 誤り
        </button>
      </div>
      {f.last.ok === false && (
        <label className="text-xs text-[var(--text-secondary)]">
          正しい値（画像を見て入力。正解に取り込まれます）
          <input
            className="num mt-1 w-full"
            value={f.last.fix ?? ""}
            maxLength={200}
            placeholder={FIX_HINT[f.type] ?? "書かれているとおりに"}
            onChange={(e) => onFix(e.target.value)}
          />
        </label>
      )}
    </div>
  );
}

/** Same format the VLM is asked for, so the person's value and the reads compare directly. */
const FIX_HINT: Partial<Record<TemplateField["type"], string>> = {
  amount: "数字だけ（カンマ・¥・円は不要）",
  count: "数字だけ",
  date: "書かれているとおりに（例: 5.6.28、R05年度）",
};

/** Struck-through text the VLM left out of the value, shown so the person can check the correction was read right. */
function StruckLine({ text, compact = false }: { text: string; compact?: boolean }) {
  return (
    <div className={`${compact ? "text-[10px]" : "text-xs"} text-[var(--text-secondary)]`}>
      取り消し線（値から除外）: <s>{text}</s>
    </div>
  );
}

type JsonTab = "template" | "gt";

/** The JSON as stored on the server (not the unsaved state on screen), to inspect, copy or download. */
function SavedJson({ tpl, version }: { tpl: FormTemplate; version: number }) {
  const [tab, setTab] = useState<JsonTab>("template");
  const [text, setText] = useState<string>("");
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const p = tab === "template" ? api.template(tpl.id) : api.humanNumbers(tpl.ref_page_id);
    p.then(
      (d) => {
        setErr(null);
        setText(JSON.stringify(d, null, 2));
      },
      (e: Error) => setErr(e.message),
    );
  }, [tab, tpl.id, tpl.ref_page_id, version]);

  const filename = tab === "template" ? `template-${tpl.id}.json` : `numeric-gt-${tpl.page_key}.json`;
  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="card flex flex-col gap-2 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          className={tab === "template" ? "primary !py-0.5 text-xs" : "ghost !py-0.5 text-xs"}
          onClick={() => setTab("template")}
        >
          テンプレート
        </button>
        <button
          className={tab === "gt" ? "primary !py-0.5 text-xs" : "ghost !py-0.5 text-xs"}
          onClick={() => setTab("gt")}
        >
          このページの正解
        </button>
        <div className="ml-auto flex gap-2">
          <button
            className="ghost !py-0.5 text-xs"
            disabled={!text}
            onClick={() =>
              navigator.clipboard.writeText(text).then(() => {
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              })
            }
          >
            {copied ? "コピーしました" : "コピー"}
          </button>
          <button className="ghost !py-0.5 text-xs" disabled={!text} onClick={download} title={filename}>
            ダウンロード
          </button>
        </div>
      </div>
      <p className="text-[11px] text-[var(--text-secondary)]">
        {tab === "template" ? `template-${tpl.id}.json` : `numeric-gt-${tpl.page_key}.json`} ·
        サーバに保存されている内容（未保存の変更は含みません）
      </p>
      {err ? (
        <p className="text-sm text-[var(--diff-bad)]">{err}</p>
      ) : (
        <pre className="max-h-[70vh] overflow-auto rounded border border-[var(--hairline)] bg-[var(--surface-1)] p-3 text-xs leading-relaxed">
          {text || "読み込み中…"}
        </pre>
      )}
    </div>
  );
}

/** One "read all again" button whose menu says what each way of rereading keeps and replaces. */
function ReadAllMenu({ disabled, onFixed, onAuto }: { disabled: boolean; onFixed: () => void; onAuto: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const items: [string, string, () => void][] = [
    ["今の設定で読み直す", "欄の名前・種類・書かれ方はそのまま。値だけを読む（名前や種類を直したあとに）", onFixed],
    ["自動判定で読み直す", "名前が空の欄には推定した名前を入れ、種類と書かれ方は VLM の推定で置き換える", onAuto],
  ];
  return (
    <div ref={ref} className="relative">
      <button
        className="secondary"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        すべての欄を読み直す ▾
      </button>
      {open && (
        <div
          role="menu"
          className="absolute left-0 top-full z-20 mt-1 w-80 rounded-md border border-[var(--hairline)] bg-[var(--surface-1)] p-1 shadow-lg"
        >
          {items.map(([label, desc, run]) => (
            <button
              key={label}
              role="menuitem"
              className="block w-full rounded px-3 py-2 text-left hover:bg-[var(--diff-good-bg)]"
              onClick={() => {
                setOpen(false);
                run();
              }}
            >
              <span className="block text-sm">{label}</span>
              <span className="block text-[11px] text-[var(--text-secondary)]">{desc}</span>
            </button>
          ))}
          <p className="border-t border-[var(--hairline)] px-3 py-1.5 text-[11px] text-[var(--text-secondary)]">
            読み直した欄の ○ / × は消えます
          </p>
        </div>
      )}
    </div>
  );
}

const splitOptions = (t: string) => [
  ...new Set(
    t
      .split(/[,、，\s]+/)
      .map((x) => x.trim())
      .filter(Boolean),
  ),
];

/** The options of a choice field, typed once per form as a comma-separated list (kept as typed while editing). */
function OptionsInput({
  options,
  onChange,
  onEnter,
}: {
  options: string[];
  onChange: (o: string[]) => void;
  onEnter: (o: string[]) => void;
}) {
  const [draft, setDraft] = useState(options.join(", "));
  const [synced, setSynced] = useState(options);
  if (synced !== options && splitOptions(draft).join("\u0000") !== options.join("\u0000")) {
    // filled from outside (e.g. the VLM transcribed the options): show them
    setSynced(options);
    setDraft(options.join(", "));
  }
  return (
    <label className="block text-xs text-[var(--text-secondary)]">
      選択肢（帳票に並んでいる順に、読点かカンマで区切る。Enter で読み直す）
      <input
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          onChange(splitOptions(e.target.value));
        }}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          onEnter(splitOptions(draft));
        }}
        className="mt-0.5 block w-full rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1 text-sm text-[var(--text-primary)]"
        placeholder="例: 中間, 予定, 確定, 修正, 更正, 決定, その他"
      />
      {options.length === 0 && (
        <span className="text-[11px] text-[var(--prov-human)]">
          選択肢が空のときは、普通の文字として読みます。「自動判定で読み直す」で VLM に書き起こさせることもできます
        </span>
      )}
    </label>
  );
}

/** Which calendar a date read is in, and the Gregorian date it stands for. */
function DateLine({ d, compact = false }: { d: ParsedDate | null | undefined; compact?: boolean }) {
  const cls = compact ? "block text-[10px]" : "block text-xs";
  if (!d) return null;
  if (!d.calendar) return <span className={`${cls} text-[var(--prov-human)]`}>日付として読めません</span>;
  const ymd = d.day ? `${d.year}年${d.month}月${d.day}日` : d.month ? `${d.year}年${d.month}月` : `${d.year}年`;
  const cal =
    d.calendar === "wareki"
      ? `和暦（${d.era}${d.era_written ? "" : compact ? "・推定" : "・元号の記載なし"}）`
      : "西暦";
  return (
    <span className={`${cls} text-[var(--text-secondary)]`}>
      <span className={d.calendar === "wareki" ? "text-[var(--prov-vlm)]" : ""}>{cal}</span> → {ymd}
      {d.fiscal ? "度" : ""}
      {!compact && d.iso ? `（${d.iso}）` : ""}
      {d.warning && <span className="ml-1 text-[var(--diff-bad)]">⚠ {d.warning}</span>}
    </span>
  );
}

function TrashIcon() {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M3 6h18" />
      <path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" />
      <path d="M19 6l-1 14a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1L5 6" />
      <path d="M10 11v6M14 11v6" />
    </svg>
  );
}
