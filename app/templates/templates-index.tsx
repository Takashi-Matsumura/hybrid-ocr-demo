"use client";

import { useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useState } from "react";
import { api, type Dataset, type FormTemplate, type PageSummary } from "../lib/api";

export function TemplatesIndex() {
  const router = useRouter();
  const [templates, setTemplates] = useState<FormTemplate[] | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [dsId, setDsId] = useState<number | null>(null);
  const [pages, setPages] = useState<PageSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // cacheComponents keeps this page mounted but hidden (React Activity) while the editor is open, so
  // "busy" set by create() survived the round trip and left every panel disabled; reset it on hide
  useLayoutEffect(
    () => () => {
      setBusy(false);
      setErr(null);
    },
    [],
  );
  useEffect(() => {
    api.templates().then(setTemplates, (e: Error) => setErr(e.message));
    api.datasets().then((all) => {
      const real = all.filter((d) => d.source === "real");
      setDatasets(real);
      if (real.length) setDsId(real[0].id);
    }, () => {});
  }, []);
  useEffect(() => {
    if (dsId != null) api.datasetPages(dsId).then(setPages, (e: Error) => setErr(e.message));
  }, [dsId]);

  async function create(p: PageSummary) {
    setBusy(true);
    try {
      const { id } = await api.createTemplate(`${p.page_key} の帳票`, p.id);
      router.push(`/templates/${id}`);
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  }

  const used = new Map((templates ?? []).map((t) => [t.ref_page_id, t]));
  return (
    <div className="flex flex-col gap-6">
      {err && <p className="text-sm text-[var(--diff-bad)]">{err}</p>}
      <section className="flex flex-col gap-2">
        <div className="flex items-center gap-3">
          <h2 className="font-semibold">見本のページ</h2>
          <select value={dsId ?? ""} onChange={(e) => setDsId(Number(e.target.value))} className="rounded border border-[var(--hairline)] bg-[var(--surface-1)] text-sm">
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          <span className="text-xs text-[var(--text-secondary)]">
            テンプレート {templates?.length ?? 0} 件 · 緑 = 欄のあるテンプレート · 「判定 済/全欄」と正解の登録状態を表示 · パネルを押すと開きます（「＋ 作る」は新しく作ります）
          </span>
        </div>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
          {pages.map((p) => {
            const t = used.get(p.id);
            const made = !!t && t.fields.length > 0; // a template with at least one field: shown green
            return (
              <button
                key={p.id}
                disabled={busy}
                onClick={() => (t ? router.push(`/templates/${t.id}`) : create(p))}
                className={`card flex flex-col gap-1 p-2 text-left ${
                  made
                    ? "!border-[var(--prov-vlm)] !bg-[var(--diff-good-bg)] hover:!border-[var(--text-primary)]"
                    : "hover:border-[var(--axis)]"
                }`}
              >
                <div className="flex h-40 w-full items-center justify-center overflow-hidden bg-[var(--page)]">
                  {/* eslint-disable-next-line @next/next/no-img-element -- local worker image */}
                  <img src={api.imageUrl(p.id)} alt={p.page_key} loading="lazy" className="max-h-full max-w-full object-contain" />
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold">{p.page_key}</span>
                  {!t ? (
                    <span className="whitespace-nowrap text-xs text-[var(--text-secondary)]">＋ 作る</span>
                  ) : made ? (
                    <span className="whitespace-nowrap rounded-full bg-[var(--prov-vlm)] px-2 py-0.5 text-[11px] font-medium text-white">
                      {t.fields.length} 欄
                    </span>
                  ) : (
                    <span className="whitespace-nowrap rounded-full border border-[var(--hairline)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
                      欄なし
                    </span>
                  )}
                </div>
                {t && (
                  <div className="flex flex-col text-[11px] leading-tight text-[var(--text-secondary)]">
                    {t.name !== `${p.page_key} の帳票` && (
                      <span className="truncate text-[var(--text-primary)]" title={t.name}>
                        {t.name}
                      </span>
                    )}
                    <span>
                      {new Date(t.updated_at * 1000).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} 保存
                    </span>
                  </div>
                )}
                {made && <TemplateStatus t={t} />}
              </button>
            );
          })}
        </div>
      </section>
    </div>
  );
}

/** Where a template stands for data preparation: how many fields are judged, and whether the page's GT has them. */
function TemplateStatus({ t }: { t: FormTemplate }) {
  const n = t.fields.length;
  const ok = t.fields.filter((f) => f.last?.ok === true).length;
  const ng = t.fields.filter((f) => f.last?.ok === false).length;
  const noFix = t.fields.filter((f) => f.last?.ok === false && !f.last.fix?.trim()).length;
  const pending = n - ok - ng;
  const g = t.gt_status;
  const gt = !g
    ? null
    : g.in_gt > 0 && g.synced
      ? { label: `正解 登録済 ${g.in_gt}`, cls: "bg-[var(--prov-vlm)] text-white", tip: "判定した欄はすべて正解に入っています" }
      : g.in_gt === 0 && g.ready === 0
        ? { label: "正解 なし", cls: "border border-[var(--hairline)] text-[var(--text-secondary)]", tip: "正解に入れられる欄がまだありません（○ か、× と正しい値の入力が必要）" }
        : g.in_gt === 0
          ? { label: "正解 未登録", cls: "border border-[var(--prov-human)] text-[var(--prov-human)]", tip: `正解に入れられる欄が ${g.ready} あります。テンプレートを開いて保存すると登録されます` }
          : { label: "正解 要更新", cls: "border border-[var(--prov-human)] text-[var(--prov-human)]", tip: `正解に入っている内容と今の判定が違います（登録済み ${g.in_gt} / 今の判定では ${g.ready}）。テンプレートを開いて保存すると更新されます` };
  return (
    <div className="flex flex-wrap items-center gap-1 text-[11px] leading-tight">
      <span
        className={pending ? "text-[var(--prov-human)]" : "text-[var(--text-secondary)]"}
        title={`○ ${ok} / × ${ng} / 未判定 ${pending}`}
      >
        判定 {ok + ng}/{n}
      </span>
      {noFix > 0 && (
        <span className="text-[var(--diff-bad)]" title="× を付けたが正しい値が入力されていない欄">
          · × 値未入力 {noFix}
        </span>
      )}
      {gt && (
        <span className={`ml-auto whitespace-nowrap rounded-full px-1.5 py-0.5 ${gt.cls}`} title={gt.tip}>
          {gt.label}
        </span>
      )}
    </div>
  );
}
