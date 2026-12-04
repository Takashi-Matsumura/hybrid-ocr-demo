"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Dataset } from "../lib/api";

export function GtDatasets() {
  const [ds, setDs] = useState<Dataset[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.datasets().then(setDs, (e: Error) => setErr(e.message));
  }, []);

  if (err) return <p className="text-sm text-[var(--diff-bad)]">{err}</p>;
  if (!ds) return <p className="text-sm">読み込み中…</p>;
  return (
    <section className="card">
      <table className="data">
        <thead>
          <tr>
            <th>データセット</th>
            <th>種類</th>
            <th className="r">ページ</th>
            <th className="r">正解あり</th>
          </tr>
        </thead>
        <tbody>
          {ds.map((d) => (
            <tr key={d.id}>
              <td>
                <Link className="underline" href={`/gt/${d.id}`}>
                  {d.name}
                </Link>
              </td>
              <td>{d.source === "real" ? "実スキャン" : "合成"}</td>
              <td className="r num">{d.n_pages}</td>
              <td className="r num">
                {d.n_gt ?? 0} / {d.n_pages}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-[var(--text-secondary)]">
        合成データの正解は生成時に作られています。実スキャンはここで 1 ページずつ作ります。
      </p>
    </section>
  );
}
