"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Dataset, type PageSummary } from "../../lib/api";

export function GtPages({ dsId }: { dsId: number }) {
  const [pages, setPages] = useState<PageSummary[] | null>(null);
  const [ds, setDs] = useState<Dataset | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [mode, setMode] = useState<"lines" | "numbers" | "entry">("entry");

  useEffect(() => {
    api.datasetPages(dsId).then(setPages, (e: Error) => setErr(e.message));
    api.datasets().then((all) => setDs(all.find((d) => d.id === dsId) ?? null), () => {});
  }, [dsId]);

  if (err) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!pages) return <p className="text-sm">読み込み中…</p>;
  const done = pages.filter((p) => p.gt_source).length;
  const numTotal = pages.reduce((s, p) => s + (p.n_num ?? 0), 0);
  const numVerified = pages.reduce((s, p) => s + (p.n_num_verified ?? 0), 0);
  const entryDone = pages.filter((p) => p.hnum_done).length;
  const entryItems = pages.reduce((s, p) => s + (p.n_hnum ?? 0), 0);
  const suffix = { lines: "", numbers: "/numbers", entry: "/entry" }[mode];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-4">
        <Link href="/gt" className="text-sm underline">
          ← データセット
        </Link>
        <h1 className="text-xl font-semibold">{ds?.name ?? `データセット #${dsId}`}</h1>
        <span className="text-sm text-[var(--text-secondary)]">
          {mode === "entry" && `数値の入力 完了 ${entryDone} / ${pages.length} ページ（${entryItems} 項目）`}
          {mode === "numbers" && `Claude の下書き 確認済み ${numVerified} / ${numTotal} 項目`}
          {mode === "lines" && `行の正解 ${done} / ${pages.length} ページ`}
        </span>
        <div className="ml-auto flex gap-1 text-sm">
          <button className={mode === "entry" ? "primary !py-1" : "ghost"} onClick={() => setMode("entry")}>
            数値の入力
          </button>
          <button className={mode === "numbers" ? "primary !py-1" : "ghost"} onClick={() => setMode("numbers")}>
            Claude の下書き
          </button>
          <button className={mode === "lines" ? "primary !py-1" : "ghost"} onClick={() => setMode("lines")}>
            行ごとの正解
          </button>
        </div>
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
        {pages.map((p) => (
          <Link key={p.id} href={`/gt/${dsId}/${p.id}${suffix}`} className="card flex flex-col gap-1 p-2 hover:border-[var(--axis)]">
            <div className="flex h-40 items-center justify-center overflow-hidden bg-[var(--page)]">
              {/* eslint-disable-next-line @next/next/no-img-element -- local worker image */}
              <img src={api.imageUrl(p.id)} alt={p.page_key} loading="lazy" className="max-h-full max-w-full object-contain" />
            </div>
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium">{p.page_key}</span>
              {mode === "entry" ? (
                p.hnum_done ? (
                  <span className="whitespace-nowrap text-[var(--prov-vlm)]">完了 {p.n_hnum ?? 0} 項目</span>
                ) : p.n_hnum ? (
                  <span className="whitespace-nowrap text-[var(--prov-human)]">入力中 {p.n_hnum} 項目</span>
                ) : (
                  <span className="text-[var(--text-secondary)]">未入力</span>
                )
              ) : p.gt_source ? (
                <span className="text-[var(--prov-vlm)]">正解 {p.n_gt_lines ?? 0} 行</span>
              ) : (
                <span className="text-[var(--text-secondary)]">未作成</span>
              )}
            </div>
            <div className="flex items-center justify-between text-[10px] text-[var(--text-secondary)]">
              <span>
                {p.width}×{p.height}
              </span>
              {mode === "numbers" && p.n_num ? (
                <span className={p.n_num_verified === p.n_num ? "text-[var(--prov-vlm)]" : ""}>
                  数値 確認 {p.n_num_verified ?? 0}/{p.n_num}
                </span>
              ) : null}
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
