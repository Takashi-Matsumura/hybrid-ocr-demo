"use client";

import { useEffect, useState } from "react";
import { api, type Dataset, type Meta, type RunConfig } from "./lib/api";

const KINDS = ["clean", "lowres", "blur", "skew", "jpeg", "noise", "stamp", "mixed"];

export function ExperimentForm() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [dsId, setDsId] = useState<number | null>(null);
  const [cfg, setCfg] = useState<RunConfig | null>(null);
  const [vlm2, setVlm2] = useState("gemma-4-12b");
  const [kinds, setKinds] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api.meta(), api.datasets()])
      .then(([m, d]) => {
        setMeta(m);
        setCfg({ ...m.defaults, method: "C" });
        setDatasets(d);
        setDsId(d[0]?.id ?? null);
      })
      .catch((e: Error) => setMsg(`ワーカーに接続できません: ${e.message}`));
  }, []);

  if (!meta || !cfg) return <div className="card text-sm">{msg ?? "読み込み中…"}</div>;

  const set = <K extends keyof RunConfig>(k: K, v: RunConfig[K]) => setCfg({ ...cfg, [k]: v });
  const m = cfg.method;
  const usesOcr = m !== "B";
  const usesVlm = m !== "A";
  const hybrid = m === "C" || m === "D";

  async function submit() {
    if (dsId == null || !cfg) return;
    setBusy(true);
    setMsg(null);
    const config: Partial<RunConfig> = {
      ...cfg,
      vlm_models: m === "D" ? [cfg.vlm_models[0], vlm2] : [cfg.vlm_models[0]],
      dispute: m === "D" ? "vote" : cfg.dispute,
      page_filter: kinds.length ? { kind: kinds } : null,
    };
    try {
      const r = await api.createRun(dsId, config);
      setMsg(`実行 #${r.id} をキューに入れました`);
    } catch (e) {
      setMsg(`エラー: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <label className="field">
          データセット
          <select value={dsId ?? ""} onChange={(e) => setDsId(Number(e.target.value))}>
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}（{d.source}・{d.n_pages} ページ・正解 {d.n_gt}）
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          方式
          <select value={m} onChange={(e) => set("method", e.target.value as RunConfig["method"])}>
            {Object.entries(meta.methods).map(([k, v]) => (
              <option key={k} value={k}>
                {k}: {v}
              </option>
            ))}
          </select>
        </label>
        {usesOcr && (
          <label className="field">
            OCR エンジン
            <select value={cfg.ocr_engine} onChange={(e) => set("ocr_engine", e.target.value)}>
              {meta.ocr_engines.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        )}
        {usesVlm && (
          <label className="field">
            {m === "B" ? "VLM（ページ全体）" : "VLM（再読 1）"}
            <select value={cfg.vlm_models[0]} onChange={(e) => set("vlm_models", [e.target.value])}>
              {meta.vlm_models.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        )}
        {m === "D" && (
          <label className="field">
            VLM（合議 2）
            <select value={vlm2} onChange={(e) => setVlm2(e.target.value)}>
              {meta.vlm_models.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        )}
        {hybrid && (
          <>
            <label className="field">
              閾値 τ（{cfg.tau.toFixed(2)}）
              <input
                type="range"
                min={0.5}
                max={1}
                step={0.01}
                value={cfg.tau}
                onChange={(e) => set("tau", Number(e.target.value))}
              />
            </label>
            <label className="field">
              確信度の単位
              <select value={cfg.route_by} onChange={(e) => set("route_by", e.target.value as RunConfig["route_by"])}>
                <option value="line">行</option>
                <option value="min_char">文字の最小値（無ければ行）</option>
              </select>
            </label>
            {m === "C" && (
              <label className="field">
                食い違ったとき
                <select value={cfg.dispute} onChange={(e) => set("dispute", e.target.value as RunConfig["dispute"])}>
                  <option value="human">人の確認に回す</option>
                  <option value="prefer_vlm">VLM を採用</option>
                  <option value="prefer_ocr">OCR を採用</option>
                </select>
              </label>
            )}
            <label className="field">
              再読の範囲
              <select
                value={cfg.reread_scope}
                onChange={(e) => set("reread_scope", e.target.value as RunConfig["reread_scope"])}
              >
                <option value="routed">τ 未満の行だけ</option>
                <option value="all">全行（τ の曲線を正確に出せる・遅い）</option>
              </select>
            </label>
          </>
        )}
        <label className="field">
          ページ数の上限（空欄で全部）
          <input
            type="number"
            min={1}
            value={cfg.limit ?? ""}
            onChange={(e) => set("limit", e.target.value ? Number(e.target.value) : null)}
          />
        </label>
      </div>
      <fieldset className="flex flex-wrap items-center gap-3 text-sm">
        <legend className="mb-1 text-[13px] text-[var(--text-secondary)]">劣化の種類で絞る（未選択なら全部）</legend>
        {KINDS.map((k) => (
          <label key={k} className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={kinds.includes(k)}
              onChange={(e) => setKinds(e.target.checked ? [...kinds, k] : kinds.filter((x) => x !== k))}
            />
            {k}
          </label>
        ))}
      </fieldset>
      <div className="flex items-center gap-4">
        <button className="primary" disabled={busy || dsId == null} onClick={submit}>
          実行
        </button>
        {msg && <span className="text-sm text-[var(--text-secondary)]">{msg}</span>}
      </div>
      <p className="text-xs text-[var(--text-secondary)]">
        VLM は 127.0.0.1:8090 で 1 つずつ起動します（必要に応じて自動で切り替え）。実行は 1 件ずつ順番に処理されます。
      </p>
    </section>
  );
}
