"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { LineChart } from "../components/line-chart";
import { api, ms, pct, runLabel, type SummaryRow } from "../lib/api";

const NORMS = ["standard", "nfkc", "strict"];

export function Results() {
  const [norm, setNorm] = useState("standard");
  const [rows, setRows] = useState<SummaryRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [loadedNorm, setLoadedNorm] = useState<string | null>(null);
  const loading = loadedNorm !== norm;

  useEffect(() => {
    let alive = true;
    api
      .summary(norm)
      .then((r) => {
        if (!alive) return;
        setRows(r);
        setErr(null);
        setLoadedNorm(norm);
        setSel((s) => s ?? r.find((x) => x.sweep)?.run_id ?? null);
      })
      .catch((e: Error) => alive && (setErr(e.message), setLoadedNorm(norm)));
    return () => {
      alive = false;
    };
  }, [norm]);

  const kl = useMemo(() => {
    const keys = new Set<string>();
    rows?.forEach((r) => Object.keys(r.by_kind_level).forEach((k) => keys.add(k)));
    return [...keys].sort();
  }, [rows]);

  const selRow = rows?.find((r) => r.run_id === sel) ?? null;
  const sweep = selRow?.sweep?.points ?? [];

  return (
    <div className={`flex flex-col gap-6 ${loading && rows ? "opacity-60" : ""}`}>
      <div className="flex items-center gap-4">
        <label className="field flex-row items-center gap-2">
          正規化
          <select value={norm} onChange={(e) => setNorm(e.target.value)}>
            {NORMS.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <span className="text-xs text-[var(--text-secondary)]">
          指標はすべて保存済みの出力と現在の正解から計算した実測値です（推定値は含みません）。
        </span>
      </div>
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}
      {!rows && !err && <p className="text-sm">読み込み中…</p>}

      {rows && (
        <section className="card overflow-x-auto">
          <h2 className="mb-2 font-semibold">方式 × モデル</h2>
          <table className="data">
            <thead>
              <tr>
                <th>#</th>
                <th>設定</th>
                <th className="r">ページ</th>
                <th className="r">CER</th>
                <th className="r" title="人の確認に回った行を正解に置き換えた場合（楽観的な上限）">CER（人の確認後）</th>
                <th className="r">項目の完全一致</th>
                <th className="r" title="OCR で正しかった文字のうち、最終結果で誤りになった割合">改悪率</th>
                <th className="r" title="OCR で誤っていた文字のうち、最終結果で正しくなった割合">改善率</th>
                <th className="r" title="OCR より増えた挿入文字数">余計な挿入</th>
                <th className="r">再読率</th>
                <th className="r">人の確認率</th>
                <th className="r">行の検出漏れ</th>
                <th className="r">時間/ページ</th>
                <th className="r" title="サンプリングした RSS の最大値。llama-server は mmap したモデル重みを含む">
                  ピーク RSS（worker / VLM）
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const o = r.overall;
                const c = o.change_vs_ocr;
                return (
                  <tr
                    key={r.run_id}
                    className={r.run_id === sel ? "bg-[var(--page)]" : undefined}
                    onClick={() => setSel(r.run_id)}
                    style={{ cursor: "pointer" }}
                  >
                    <td className="num">
                      <Link className="underline" href={`/runs/${r.run_id}`}>
                        {r.run_id}
                      </Link>
                    </td>
                    <td>{runLabel(r.config)}</td>
                    <td className="r num">{o.pages}</td>
                    <td className="r num font-semibold">{pct(o.cer)}</td>
                    <td className="r num">{pct(o.cer_human_resolved)}</td>
                    <td className="r num">{pct(o.field_exact, 1)}</td>
                    <td className="r num">{c ? `${pct(c.degradation_rate)} (${c.degraded})` : "–"}</td>
                    <td className="r num">{c ? `${pct(c.improvement_rate, 1)} (${c.improved})` : "–"}</td>
                    <td className="r num">{c ? c.hallucinated_ins : "–"}</td>
                    <td className="r num">{pct(o.routed_rate, 1)}</td>
                    <td className="r num">{pct(o.human_rate, 1)}</td>
                    <td className="r num">{pct(o.gt_line_miss_rate, 1)}</td>
                    <td className="r num">{ms(o.latency_ms_mean)}</td>
                    <td className="r num">
                      {Math.round(r.peak_rss_mb.worker)} / {Math.round(r.peak_rss_mb.vlm)} MB
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-[var(--text-secondary)]">
            改悪率・改善率は OCR の出力を基準にした値です（C・D のみ）。括弧内は文字数。行をクリックすると、その実行の τ 曲線（C・D）と確信度の信頼性曲線（OCR を使う方式）を下に表示します。
          </p>
        </section>
      )}

      {rows && kl.length > 0 && (
        <section className="card overflow-x-auto">
          <h2 className="mb-2 font-semibold">劣化の種類・レベル別の CER</h2>
          <table className="data">
            <thead>
              <tr>
                <th>劣化</th>
                {rows.map((r) => (
                  <th key={r.run_id} className="r" title={runLabel(r.config)}>
                    #{r.run_id} {r.method}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {kl.map((k) => (
                <tr key={k}>
                  <td>{k}</td>
                  {rows.map((r) => (
                    <td key={r.run_id} className="r num">
                      {pct(r.by_kind_level[k]?.cer)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {selRow && sweep.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="font-semibold">
            τ を動かしたとき — #{selRow.run_id} {runLabel(selRow.config)}
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">
            キャッシュした VLM の回答で各 τ を再判定した値です。
            {sweep.some((p) => !p.exact) &&
              " 破線の範囲は、再読していない行が τ 未満に入るため正確ではありません（再読の範囲を「全行」にして実行すると全域で正確になります）。"}
            {selRow.sweep?.best_tau_by_cer && ` CER 最小の τ = ${selRow.sweep.best_tau_by_cer.tau.toFixed(2)}（${pct(selRow.sweep.best_tau_by_cer.cer)}）。`}
          </p>
          <div className="grid gap-4 md:grid-cols-2">
            <LineChart
              title="CER"
              xLabel="τ"
              yLabel="CER"
              marker={selRow.config.tau}
              series={[
                { name: "CER", color: "var(--series-1)", points: sweep.map((p) => ({ x: p.tau, y: p.exact ? p.cer : null })) },
                {
                  name: "人の確認後",
                  color: "var(--series-2)",
                  points: sweep.map((p) => ({ x: p.tau, y: p.exact ? p.cer_human_resolved : null })),
                },
              ]}
            />
            <LineChart
              title="再読率・人の確認率"
              xLabel="τ"
              yLabel="行の割合"
              yMax={1}
              marker={selRow.config.tau}
              series={[
                { name: "再読率", color: "var(--series-1)", points: sweep.map((p) => ({ x: p.tau, y: p.routed_rate })) },
                { name: "人の確認率", color: "var(--series-2)", points: sweep.map((p) => ({ x: p.tau, y: p.human_rate })) },
              ]}
            />
            <LineChart
              title="改悪率（OCR で正しかった文字を誤りに変えた割合）"
              xLabel="τ"
              yLabel="改悪率"
              marker={selRow.config.tau}
              series={[
                { name: "改悪率", color: "var(--series-1)", points: sweep.map((p) => ({ x: p.tau, y: p.exact ? p.degradation_rate : null })) },
              ]}
              yFmt={(v) => `${(v * 100).toFixed(2)}%`}
            />
            <LineChart
              title="改善率（OCR の誤りを正しく直した割合）"
              xLabel="τ"
              yLabel="改善率"
              marker={selRow.config.tau}
              series={[
                { name: "改善率", color: "var(--series-1)", points: sweep.map((p) => ({ x: p.tau, y: p.exact ? p.improvement_rate : null })) },
              ]}
            />
          </div>
        </section>
      )}

      {selRow && selRow.calibration_line.some((b) => b.n > 0) && (
        <section className="grid gap-4 md:grid-cols-2">
          <LineChart
            title={`OCR 確信度の信頼性曲線（行単位）— ${selRow.config.ocr_engine}`}
            xLabel="確信度（区間の中央）"
            yLabel="行の正解率"
            xMin={0}
            xMax={1}
            yMin={0}
            yMax={1}
            diagonal
            series={[
              {
                name: "正解率",
                color: "var(--series-1)",
                points: selRow.calibration_line
                  .filter((b) => b.n > 0)
                  .map((b) => ({ x: (b.lo + b.hi) / 2, y: b.accuracy })),
              },
            ]}
          />
          <div className="card overflow-x-auto">
            <h3 className="mb-2 text-sm font-semibold">区間ごとの件数</h3>
            <table className="data">
              <thead>
                <tr>
                  <th>確信度</th>
                  <th className="r">行数</th>
                  <th className="r">正解率</th>
                </tr>
              </thead>
              <tbody>
                {selRow.calibration_line.map((b) => (
                  <tr key={b.lo}>
                    <td className="num">
                      {b.lo.toFixed(2)}–{b.hi.toFixed(2)}
                    </td>
                    <td className="r num">{b.n}</td>
                    <td className="r num">{pct(b.accuracy, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
