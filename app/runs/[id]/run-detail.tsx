"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ms, pct, runLabel, type Evaluation } from "../../lib/api";

export function RunDetail({ runId }: { runId: number }) {
  const [ev, setEv] = useState<Evaluation | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [norm, setNorm] = useState("standard");
  const [sort, setSort] = useState<"id" | "cer">("cer");

  useEffect(() => {
    api.evaluation(runId, norm).then(setEv, (e: Error) => setErr(e.message));
  }, [runId, norm]);

  if (err) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!ev) return <p className="text-sm">評価を計算中…</p>;
  const o = ev.overall;
  const c = o.change_vs_ocr;
  const pages = [...ev.per_page].sort((a, b) => (sort === "cer" ? (b.cer ?? 0) - (a.cer ?? 0) : a.page_id - b.page_id));

  const stats: [string, string][] = [
    ["CER", pct(o.cer)],
    ["CER（人の確認後）", pct(o.cer_human_resolved)],
    ["項目の完全一致", `${pct(o.field_exact, 1)}（${o.fields_total} 項目）`],
    ["改悪率", c ? `${pct(c.degradation_rate)}（${c.degraded} / ${c.base_correct} 文字）` : "–"],
    ["改善率", c ? `${pct(c.improvement_rate, 1)}（${c.improved} / ${c.base_wrong} 文字）` : "–"],
    ["余計な挿入", c ? `${c.hallucinated_ins} 文字` : "–"],
    ["再読率", pct(o.routed_rate, 1)],
    ["人の確認率", pct(o.human_rate, 1)],
    ["行の検出漏れ", pct(o.gt_line_miss_rate, 1)],
    ["時間/ページ（平均・中央値）", `${ms(o.latency_ms_mean)} / ${ms(o.latency_ms_median)}`],
    ["ピーク RSS（worker / VLM）", `${Math.round(ev.peak_rss_mb.worker)} / ${Math.round(ev.peak_rss_mb.vlm)} MB`],
  ];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center gap-4">
        <h1 className="text-xl font-semibold">
          実行 #{runId} — {runLabel(ev.config)}
        </h1>
        <label className="field flex-row items-center gap-2">
          正規化
          <select value={norm} onChange={(e) => setNorm(e.target.value)}>
            <option>standard</option>
            <option>nfkc</option>
            <option>strict</option>
          </select>
        </label>
      </div>
      <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {stats.map(([k, v]) => (
          <div key={k} className="card">
            <div className="text-xs text-[var(--text-secondary)]">{k}</div>
            <div className="mt-1 text-lg">{v}</div>
          </div>
        ))}
      </section>
      <section className="card overflow-x-auto">
        <div className="mb-2 flex items-center gap-3">
          <h2 className="font-semibold">ページごと</h2>
          <button className="ghost" onClick={() => setSort(sort === "cer" ? "id" : "cer")}>
            並び順: {sort === "cer" ? "CER の悪い順" : "ページ順"}
          </button>
        </div>
        <table className="data">
          <thead>
            <tr>
              <th>ページ</th>
              <th>劣化</th>
              <th className="r">CER</th>
              <th className="r">項目</th>
              <th className="r">再読 / 行</th>
              <th className="r">人の確認</th>
              <th className="r">改悪 / 改善（文字）</th>
              <th className="r">検出漏れ</th>
              <th className="r">時間</th>
            </tr>
          </thead>
          <tbody>
            {pages.map((p) => (
              <tr key={p.page_id}>
                <td>
                  <Link className="underline" href={`/runs/${runId}/pages/${p.page_id}`}>
                    {p.page_key}
                  </Link>
                </td>
                <td>
                  {p.kind}
                  {p.level ?? ""}
                </td>
                <td className="r num">{pct(p.cer)}</td>
                <td className="r num">
                  {p.fields_correct} / {p.fields_total}
                </td>
                <td className="r num">
                  {p.routed} / {p.lines}
                </td>
                <td className="r num">{p.human}</td>
                <td className="r num">{p.degraded == null ? "–" : `${p.degraded} / ${p.improved}`}</td>
                <td className="r num">{p.gt_missed ?? "–"}</td>
                <td className="r num">{ms(p.latency_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
