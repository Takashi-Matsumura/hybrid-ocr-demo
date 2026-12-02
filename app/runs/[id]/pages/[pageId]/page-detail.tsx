"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Diff } from "../../../../components/diff";
import { api, ms, type GTLine, type Provenance, type RunPage } from "../../../../lib/api";

const PROV: Record<Provenance, { label: string; color: string }> = {
  ocr: { label: "OCR", color: "var(--prov-ocr)" },
  consensus: { label: "一致（合意）", color: "var(--prov-consensus)" },
  vlm: { label: "VLM", color: "var(--prov-vlm)" },
  human: { label: "人の確認待ち", color: "var(--prov-human)" },
};

export function PageDetail({ runId, pageId }: { runId: number; pageId: number }) {
  const [data, setData] = useState<RunPage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [gt, setGt] = useState<GTLine[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showGt, setShowGt] = useState(false);
  const [hl, setHl] = useState<number | null>(null);
  const [adopted, setAdopted] = useState(false); // GT was just built from the output: line i <-> GT i

  const load = useCallback(() => {
    api.runPage(runId, pageId).then(
      (d) => {
        setData(d);
        setGt(d.page.gt?.lines ?? []);
        setDirty(false);
        setAdopted(false);
      },
      (e: Error) => setErr(e.message),
    );
  }, [runId, pageId]);

  useEffect(load, [load]);

  if (err) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!data) return <p className="text-sm">読み込み中…</p>;
  const { page, lines } = data;
  const gtIndex = (i: number) => (adopted ? i : lines[i].gt_index);
  const matched = new Set(lines.map((_, i) => gtIndex(i)).filter((i): i is number => i != null));
  const missed = gt.map((g, i) => ({ g, i })).filter(({ i }) => !matched.has(i));

  function editGt(i: number, text: string) {
    setGt((prev) => prev.map((g, k) => (k === i ? { ...g, text } : g)));
    setDirty(true);
  }

  function adoptAsGt() {
    // start GT for a real scan from the current output (then correct line by line)
    setGt(lines.map((l) => ({ text: l.text, bbox: l.bbox, fields: {} })));
    setAdopted(true);
    setDirty(true);
  }

  async function save() {
    setSaving(true);
    try {
      await api.putGT(page.id, gt);
      load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const counts = lines.reduce<Record<string, number>>((a, l) => ((a[l.provenance] = (a[l.provenance] ?? 0) + 1), a), {});

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-4">
        <Link href={`/runs/${runId}`} className="text-sm underline">
          ← 実行 #{runId}
        </Link>
        <h1 className="text-xl font-semibold">
          {page.page_key}
          <span className="ml-2 text-sm font-normal text-[var(--text-secondary)]">
            {page.doc_type ?? ""} · {page.kind}
            {page.level ?? ""} · {page.width}×{page.height} · 正解: {page.gt_source ?? "なし"}
          </span>
        </h1>
        <span className="text-sm text-[var(--text-secondary)]">処理時間 {ms(data.latency_ms)}</span>
        <div className="ml-auto flex gap-2">
          {data.prev && (
            <Link className="ghost" href={`/runs/${runId}/pages/${data.prev}`}>
              ← 前
            </Link>
          )}
          {data.next && (
            <Link className="ghost" href={`/runs/${runId}/pages/${data.next}`}>
              次 →
            </Link>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4 text-xs">
        {(Object.keys(PROV) as Provenance[]).map((p) => (
          <span key={p} className="flex items-center gap-1">
            <span className="inline-block h-3 w-3 rounded-sm border-2" style={{ borderColor: PROV[p].color }} />
            {PROV[p].label}（{counts[p] ?? 0} 行）
          </span>
        ))}
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={showGt} onChange={(e) => setShowGt(e.target.checked)} />
          正解の bbox も表示（灰色の破線）
        </label>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <div className="card self-start p-2">
          <div className="relative">
            {/* eslint-disable-next-line @next/next/no-img-element -- local worker image, dimensions known */}
            <img src={api.imageUrl(page.id)} alt={page.page_key} className="block w-full" />
            <svg viewBox={`0 0 ${page.width} ${page.height}`} className="absolute inset-0 h-full w-full">
              {showGt &&
                gt.map(
                  (g, i) =>
                    g.bbox && (
                      <rect
                        key={`g${i}`}
                        x={g.bbox[0]}
                        y={g.bbox[1]}
                        width={g.bbox[2] - g.bbox[0]}
                        height={g.bbox[3] - g.bbox[1]}
                        fill="none"
                        stroke="#888"
                        strokeDasharray="6 4"
                        strokeWidth={2}
                      />
                    ),
                )}
              {lines.map(
                (l, i) =>
                  l.bbox && (
                    <rect
                      key={i}
                      x={l.bbox[0]}
                      y={l.bbox[1]}
                      width={l.bbox[2] - l.bbox[0]}
                      height={l.bbox[3] - l.bbox[1]}
                      fill={hl === i ? PROV[l.provenance].color : "transparent"}
                      fillOpacity={hl === i ? 0.18 : 0}
                      stroke={PROV[l.provenance].color}
                      strokeWidth={hl === i ? 4 : 2.5}
                      onPointerEnter={() => setHl(i)}
                      onPointerLeave={() => setHl(null)}
                    >
                      <title>
                        {PROV[l.provenance].label}: {l.text}
                      </title>
                    </rect>
                  ),
              )}
            </svg>
          </div>
          {lines.every((l) => !l.bbox) && (
            <p className="mt-2 text-xs text-[var(--text-secondary)]">この方式の出力には bbox がありません（ページ全体の VLM）。</p>
          )}
        </div>

        <div className="card overflow-x-auto">
          <div className="mb-2 flex items-center gap-3">
            <h2 className="font-semibold">行ごとの比較</h2>
            {gt.length === 0 && (
              <button className="ghost" onClick={adoptAsGt}>
                現在の出力から正解を作る
              </button>
            )}
            <button className="primary ml-auto" disabled={!dirty || saving} onClick={save}>
              {saving ? "保存中…" : "正解を保存"}
            </button>
          </div>
          <table className="data">
            <thead>
              <tr>
                <th>出所</th>
                <th>確信度</th>
                <th>OCR（正解との差分）</th>
                <th>VLM</th>
                <th>確定（正解との差分）</th>
                <th>正解（編集可）</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => {
                const gi = gtIndex(i);
                const g = gi != null ? gt[gi]?.text : undefined;
                const ocr = l.ocr_text ?? (l.provenance === "ocr" ? l.text : undefined);
                const stale = gi != null && g !== l.gt_text; // edited, diff not recomputed yet
                return (
                  <tr
                    key={i}
                    onPointerEnter={() => setHl(i)}
                    onPointerLeave={() => setHl(null)}
                    className={hl === i ? "bg-[var(--page)]" : undefined}
                  >
                    <td>
                      <span className="flex items-center gap-1 whitespace-nowrap">
                        <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: PROV[l.provenance].color }} />
                        {PROV[l.provenance].label}
                      </span>
                      {l.flags?.length ? <div className="text-[10px] text-[var(--text-secondary)]">{l.flags.join(", ")}</div> : null}
                    </td>
                    <td className="num">{l.ocr_conf == null ? "–" : l.ocr_conf.toFixed(3)}</td>
                    <td>{ocr == null ? "–" : <Diff ref_={l.gt_text ?? ""} hyp={ocr} ops={stale ? null : l.ops_gt_ocr} />}</td>
                    <td className="text-[var(--text-secondary)]">
                      {l.vlm1_text ?? "–"}
                      {l.vlm2_text && <div>② {l.vlm2_text}</div>}
                    </td>
                    <td>
                      <Diff ref_={l.gt_text ?? ""} hyp={l.text} ops={stale ? null : l.ops_gt_final} />
                    </td>
                    <td>
                      {gi != null ? (
                        <input
                          className="w-full rounded border border-[var(--hairline)] bg-transparent px-1"
                          value={g ?? ""}
                          onChange={(e) => editGt(gi, e.target.value)}
                        />
                      ) : (
                        <span className="text-xs text-[var(--text-secondary)]">対応する正解行なし</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {missed.length > 0 && (
            <div className="mt-4">
              <h3 className="mb-1 text-sm font-semibold">出力に対応する行が無い正解行（検出漏れなど）</h3>
              <ul className="flex flex-col gap-1 text-sm">
                {missed.map(({ g, i }) => (
                  <li key={i}>
                    <input
                      className="w-full rounded border border-[var(--hairline)] bg-transparent px-1"
                      value={g.text}
                      onChange={(e) => editGt(i, e.target.value)}
                    />
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-3 text-xs text-[var(--text-secondary)]">
            差分は正規化前の生テキストで表示しています（指標は選んだ正規化を適用して計算します）。赤字は正解と違う文字、取り消し線は欠けた文字です。
            正解を保存すると、評価は次に開いたときに計算し直されます。
          </p>
        </div>
      </div>
    </div>
  );
}
