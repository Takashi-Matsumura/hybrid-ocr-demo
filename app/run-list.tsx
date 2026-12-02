"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, runLabel, type Run } from "./lib/api";

const STATUS: Record<Run["status"], string> = {
  queued: "待機中",
  running: "実行中",
  done: "完了",
  failed: "失敗",
};

export function RunList() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const tick = () =>
      api
        .runs()
        .then((r) => alive && (setRuns(r), setErr(null)))
        .catch((e: Error) => alive && setErr(e.message));
    tick();
    const t = setInterval(tick, 3000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  return (
    <section className="card">
      <h2 className="mb-3 font-semibold">実行の履歴</h2>
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}
      <table className="data">
        <thead>
          <tr>
            <th>#</th>
            <th>データセット</th>
            <th>設定</th>
            <th>状態</th>
            <th className="r">処理済み</th>
            <th>所要時間</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id}>
              <td className="num">
                {r.status === "done" ? <Link className="underline" href={`/runs/${r.id}`}>{r.id}</Link> : r.id}
              </td>
              <td>{r.dataset}</td>
              <td>{runLabel(r.config)}</td>
              <td title={r.error ?? undefined}>
                {STATUS[r.status]}
                {r.progress && <span className="ml-2 text-[var(--text-secondary)]">{r.progress}</span>}
                {r.status === "failed" && r.error && (
                  <span className="ml-2 text-[var(--diff-bad)]">{r.error.split("\n")[0].slice(0, 80)}</span>
                )}
              </td>
              <td className="r num">{r.n_done}</td>
              <td className="num">
                {r.started_at && r.finished_at ? `${Math.round(r.finished_at - r.started_at)} s` : "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
