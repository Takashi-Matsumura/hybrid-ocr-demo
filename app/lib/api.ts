// Client-side access to the Python worker through the /api/w rewrite (see next.config.ts).

export type Provenance = "ocr" | "vlm" | "consensus" | "human";

export interface Dataset {
  id: number;
  name: string;
  source: "synth" | "real";
  n_pages: number;
  n_gt: number;
}

export interface RunConfig {
  method: "A" | "B" | "C" | "D";
  ocr_engine: string;
  vlm_models: string[];
  tau: number;
  route_by: "line" | "min_char";
  route_none: boolean;
  dispute: "human" | "prefer_vlm" | "prefer_ocr" | "vote";
  reread_scope: "routed" | "all";
  agree_norm: string;
  max_len_ratio: number;
  vlm_port: number;
  auto_switch: boolean;
  limit: number | null;
  page_filter: Record<string, (string | number)[]> | null;
}

export interface Meta {
  methods: Record<string, string>;
  ocr_engines: string[];
  vlm_models: string[];
  norm_profiles: Record<string, Record<string, unknown>>;
  disputes: string[];
  defaults: RunConfig;
}

export interface Run {
  id: number;
  dataset_id: number;
  dataset: string;
  method: string;
  config: RunConfig;
  status: "queued" | "running" | "done" | "failed";
  progress: string | null;
  error: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  n_done: number;
}

export interface ChangeStats {
  base_correct: number;
  base_wrong: number;
  degraded: number;
  improved: number;
  ins_base: number;
  ins_cand: number;
  degradation_rate: number | null;
  improvement_rate: number | null;
  hallucinated_ins: number;
}

export interface Agg {
  pages: number;
  chars: number;
  cer: number | null;
  cer_human_resolved: number | null;
  field_exact: number | null;
  fields_total: number;
  field_exact_by_name: Record<string, number | null>;
  lines: number;
  routed_rate: number | null;
  human_rate: number | null;
  vlm_rejected: number;
  gt_lines: number;
  gt_line_miss_rate: number | null;
  change_vs_ocr: ChangeStats | null;
  latency_ms_mean: number | null;
  latency_ms_median: number | null;
}

export interface SweepPoint {
  tau: number;
  cer: number | null;
  cer_human_resolved: number | null;
  routed_rate: number | null;
  human_rate: number | null;
  degradation_rate: number | null;
  improvement_rate: number | null;
  exact: boolean;
  missing_rereads: number;
}

export interface CalibBin {
  lo: number;
  hi: number;
  n: number;
  accuracy: number | null;
}

export interface Evaluation {
  run_id: number;
  method: string;
  config: RunConfig;
  norm: Record<string, unknown>;
  overall: Agg;
  by_kind: Record<string, Agg>;
  by_kind_level: Record<string, Agg>;
  per_page: {
    page_id: number;
    page_key: string;
    kind: string;
    level: number | null;
    cer: number | null;
    fields_correct: number;
    fields_total: number;
    routed: number;
    human: number;
    gt_missed: number | null;
    lines: number;
    latency_ms: number;
    degraded: number | null;
    improved: number | null;
  }[];
  calibration_line: CalibBin[];
  calibration_char: CalibBin[];
  peak_rss_mb: { worker: number; vlm: number };
  sweep: { points: SweepPoint[]; best_tau_by_cer: SweepPoint | null; route_by: string } | null;
}

export type SummaryRow = Pick<
  Evaluation,
  "run_id" | "method" | "config" | "overall" | "sweep" | "calibration_line" | "peak_rss_mb"
> & { by_kind_level: Record<string, { cer: number | null; field_exact: number | null }> };

export type Op = [tag: "equal" | "replace" | "insert" | "delete", s0: number, s1: number, d0: number, d1: number];

export interface GTLine {
  text: string;
  bbox: number[] | null;
  fields: Record<string, string>;
}

export interface PageInfo {
  id: number;
  dataset_id: number;
  page_key: string;
  width: number;
  height: number;
  doc_type: string | null;
  kind: string | null;
  level: number | null;
  gt: { lines: GTLine[] } | null;
  gt_source: string | null;
}

export interface ResultLine {
  text: string;
  bbox: number[] | null;
  provenance: Provenance;
  ocr_text?: string;
  ocr_conf?: number | null;
  vlm1_text?: string;
  vlm2_text?: string;
  routed?: boolean;
  needs_human?: boolean;
  flags?: string[];
  gt_index: number | null;
  gt_text: string | null;
  ops_gt_final: Op[] | null;
  ops_gt_ocr: Op[] | null;
}

export interface PageSummary {
  id: number;
  page_key: string;
  width: number;
  height: number;
  doc_type: string | null;
  kind: string | null;
  level: number | null;
  gt_source: string | null;
  gt_updated_at: number | null;
  n_gt_lines: number | null;
  n_num: number | null;
  n_num_verified: number | null;
  n_hnum: number | null;
  hnum_done: number | null;
}

export type NumType = "amount" | "date" | "code" | "count" | "other";
export type NumSource = "printed" | "handwritten" | "stamp";

export interface NumItem {
  id: string;
  type: NumType;
  field: string;
  value: string;
  source: NumSource;
  note: string;
  bbox: number[] | null;
  verified: boolean;
}

export interface DraftLine {
  text: string;
  bbox: number[] | null;
  confidence: number | null;
}

export interface RunPage {
  page: PageInfo;
  lines: ResultLine[];
  timing: Record<string, unknown>;
  mem: Record<string, number>;
  latency_ms: number;
  prev: number | null;
  next: number | null;
}

const BASE = "/api/w";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`${res.status} ${body.slice(0, 300)}`);
  }
  return (await res.json()) as T;
}

export const api = {
  meta: () => req<Meta>("/meta"),
  health: () => req<{ ok: boolean; vlm_loaded: string | null; queue: number }>("/health"),
  datasets: () => req<Dataset[]>("/datasets"),
  runs: () => req<Run[]>("/runs"),
  createRun: (dataset_id: number, config: Partial<RunConfig>) =>
    req<{ id: number }>("/runs", { method: "POST", body: JSON.stringify({ dataset_id, config }) }),
  evaluation: (id: number, norm: string) => req<Evaluation>(`/runs/${id}/eval?norm=${encodeURIComponent(norm)}`),
  summary: (norm: string) => req<SummaryRow[]>(`/summary?norm=${encodeURIComponent(norm)}`),
  runPage: (runId: number, pageId: number) => req<RunPage>(`/runs/${runId}/pages/${pageId}`),
  putGT: (pageId: number, lines: GTLine[]) =>
    req<{ ok: boolean }>(`/pages/${pageId}/gt`, { method: "PUT", body: JSON.stringify({ lines }) }),
  datasetPages: (dsId: number) => req<PageSummary[]>(`/datasets/${dsId}/pages`),
  page: (pageId: number) => req<PageInfo>(`/pages/${pageId}`),
  gtDraft: (pageId: number, engine: string) =>
    req<{ engine: string; latency_ms: number; lines: DraftLine[] }>(
      `/pages/${pageId}/gt/draft?engine=${encodeURIComponent(engine)}`,
      { method: "POST" },
    ),
  numbers: (pageId: number) => req<{ items: NumItem[]; updated_at: number | null }>(`/pages/${pageId}/numbers`),
  putNumbers: (pageId: number, items: NumItem[]) =>
    req<{ ok: boolean }>(`/pages/${pageId}/numbers`, { method: "PUT", body: JSON.stringify({ items }) }),
  humanNumbers: (pageId: number) =>
    req<{ items: NumItem[]; done: boolean; updated_at: number | null }>(`/pages/${pageId}/numbers/human`),
  putHumanNumbers: (pageId: number, items: NumItem[], done: boolean) =>
    req<{ ok: boolean }>(`/pages/${pageId}/numbers/human`, { method: "PUT", body: JSON.stringify({ items, done }) }),
  imageUrl: (pageId: number) => `${BASE}/pages/${pageId}/image`,
};

export const pct = (v: number | null | undefined, d = 2) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
export const ms = (v: number | null | undefined) => (v == null ? "–" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${v.toFixed(0)} ms`);

export function runLabel(c: RunConfig): string {
  if (c.method === "A") return `A · ${c.ocr_engine}`;
  if (c.method === "B") return `B · ${c.vlm_models[0]}`;
  const vl = c.method === "D" ? c.vlm_models.slice(0, 2).join(" + ") : c.vlm_models[0];
  return `${c.method} · ${c.ocr_engine} → ${vl} · τ=${c.tau}${c.method === "C" ? ` · ${c.dispute}` : ""}`;
}
