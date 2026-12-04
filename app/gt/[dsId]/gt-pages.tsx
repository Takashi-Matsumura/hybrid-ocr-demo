"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Dataset, type PageSummary } from "../../lib/api";

export function GtPages({ dsId }: { dsId: number }) {
  const [pages, setPages] = useState<PageSummary[] | null>(null);
  const [ds, setDs] = useState<Dataset | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.datasetPages(dsId).then(setPages, (e: Error) => setErr(e.message));
    api.datasets().then((all) => setDs(all.find((d) => d.id === dsId) ?? null), () => {});
  }, [dsId]);

  if (err) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!pages) return <p className="text-sm">読み込み中…</p>;
  const done = pages.filter((p) => p.gt_source).length;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-4">
        <Link href="/gt" className="text-sm underline">
          ← データセット
        </Link>
        <h1 className="text-xl font-semibold">{ds?.name ?? `データセット #${dsId}`}</h1>
        <span className="text-sm text-[var(--text-secondary)]">
          正解あり {done} / {pages.length} ページ
        </span>
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
        {pages.map((p) => (
          <Link key={p.id} href={`/gt/${dsId}/${p.id}`} className="card flex flex-col gap-1 p-2 hover:border-[var(--axis)]">
            <div className="flex h-40 items-center justify-center overflow-hidden bg-[var(--page)]">
              {/* eslint-disable-next-line @next/next/no-img-element -- local worker image */}
              <img src={api.imageUrl(p.id)} alt={p.page_key} loading="lazy" className="max-h-full max-w-full object-contain" />
            </div>
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium">{p.page_key}</span>
              {p.gt_source ? (
                <span className="text-[var(--prov-vlm)]">正解 {p.n_gt_lines ?? 0} 行</span>
              ) : (
                <span className="text-[var(--text-secondary)]">未作成</span>
              )}
            </div>
            <div className="text-[10px] text-[var(--text-secondary)]">
              {p.width}×{p.height}
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
