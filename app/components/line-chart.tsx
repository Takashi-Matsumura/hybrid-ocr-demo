"use client";

import { useId, useMemo, useState } from "react";

export interface Series {
  name: string;
  color: string; // CSS color / var()
  points: { x: number; y: number | null }[];
  dashed?: boolean;
}

interface Props {
  title: string;
  series: Series[];
  xLabel: string;
  yLabel: string;
  xFmt?: (v: number) => string;
  yFmt?: (v: number) => string;
  yMin?: number;
  yMax?: number;
  xMin?: number;
  xMax?: number;
  marker?: number | null; // vertical reference line (e.g. chosen tau)
  diagonal?: boolean; // y = x reference (calibration)
  height?: number;
}

const W = 520;
const PAD = { l: 52, r: 96, t: 12, b: 36 };

export function LineChart({
  title,
  series,
  xLabel,
  yLabel,
  xFmt = (v) => v.toFixed(2),
  yFmt = (v) => `${(v * 100).toFixed(1)}%`,
  yMin,
  yMax,
  xMin,
  xMax,
  marker,
  diagonal,
  height = 260,
}: Props) {
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const H = height;
  const xs = useMemo(
    () => Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.x)))).sort((a, b) => a - b),
    [series],
  );
  const ys = series.flatMap((s) => s.points.map((p) => p.y).filter((y): y is number => y != null));
  const x0 = xMin ?? Math.min(...xs);
  const x1 = xMax ?? Math.max(...xs);
  const y0 = yMin ?? 0;
  const y1 = yMax ?? Math.max(1e-6, ...ys) * 1.1;
  const sx = (x: number) => PAD.l + ((x - x0) / (x1 - x0 || 1)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => H - PAD.b - ((y - y0) / (y1 - y0 || 1)) * (H - PAD.t - PAD.b);
  const yTicks = Array.from({ length: 5 }, (_, i) => y0 + ((y1 - y0) * i) / 4);
  const xTicks = Array.from({ length: 6 }, (_, i) => x0 + ((x1 - x0) * i) / 5);

  if (!xs.length || !ys.length) {
    return (
      <figure className="card">
        <figcaption className="mb-2 text-sm font-semibold">{title}</figcaption>
        <p className="text-sm text-[var(--text-secondary)]">データがありません</p>
      </figure>
    );
  }

  function onMove(e: React.PointerEvent<SVGRectElement>) {
    const rect = e.currentTarget.ownerSVGElement!.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0;
    xs.forEach((x, i) => {
      if (Math.abs(sx(x) - px) < Math.abs(sx(xs[best]) - px)) best = i;
    });
    setHover(best);
  }

  const hx = hover != null ? xs[hover] : null;

  return (
    <figure className="card">
      <figcaption className="mb-1 text-sm font-semibold">{title}</figcaption>
      {series.length >= 2 && (
        <div className="mb-1 flex flex-wrap gap-4 text-xs text-[var(--text-secondary)]">
          {series.map((s) => (
            <span key={s.name} className="flex items-center gap-1">
              <svg width="16" height="4" aria-hidden>
                <line x1="0" y1="2" x2="16" y2="2" stroke={s.color} strokeWidth="2" strokeDasharray={s.dashed ? "4 3" : undefined} />
              </svg>
              {s.name}
            </span>
          ))}
        </div>
      )}
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-labelledby={`${id}-t`}>
          <title id={`${id}-t`}>{title}</title>
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={PAD.l} x2={W - PAD.r} y1={sy(t)} y2={sy(t)} stroke="var(--hairline)" />
              <text x={PAD.l - 6} y={sy(t)} dy="0.32em" textAnchor="end" fontSize="10" fill="var(--text-secondary)" className="num">
                {yFmt(t)}
              </text>
            </g>
          ))}
          {xTicks.map((t) => (
            <text key={t} x={sx(t)} y={H - PAD.b + 14} textAnchor="middle" fontSize="10" fill="var(--text-secondary)" className="num">
              {xFmt(t)}
            </text>
          ))}
          <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="var(--axis)" />
          <text x={(PAD.l + W - PAD.r) / 2} y={H - 4} textAnchor="middle" fontSize="11" fill="var(--text-secondary)">
            {xLabel}
          </text>
          <text x={12} y={(PAD.t + H - PAD.b) / 2} textAnchor="middle" fontSize="11" fill="var(--text-secondary)" transform={`rotate(-90 12 ${(PAD.t + H - PAD.b) / 2})`}>
            {yLabel}
          </text>
          {diagonal && (
            <line x1={sx(Math.max(x0, y0))} y1={sy(Math.max(x0, y0))} x2={sx(Math.min(x1, y1))} y2={sy(Math.min(x1, y1))} stroke="var(--axis)" strokeDasharray="3 3" />
          )}
          {marker != null && marker >= x0 && marker <= x1 && (
            <line x1={sx(marker)} x2={sx(marker)} y1={PAD.t} y2={H - PAD.b} stroke="var(--text-secondary)" strokeDasharray="2 3" />
          )}
          {series.map((s) => {
            const pts = s.points.filter((p): p is { x: number; y: number } => p.y != null);
            const d = pts.map((p, i) => `${i ? "L" : "M"}${sx(p.x)},${sy(p.y)}`).join("");
            const last = pts[pts.length - 1];
            return (
              <g key={s.name}>
                <path d={d} fill="none" stroke={s.color} strokeWidth="2" strokeDasharray={s.dashed ? "4 3" : undefined} />
                {series.length <= 4 && last && (
                  <text x={sx(last.x) + 6} y={sy(last.y)} dy="0.32em" fontSize="10" fill="var(--text-secondary)">
                    {s.name}
                  </text>
                )}
              </g>
            );
          })}
          {hx != null && (
            <g pointerEvents="none">
              <line x1={sx(hx)} x2={sx(hx)} y1={PAD.t} y2={H - PAD.b} stroke="var(--axis)" />
              {series.map((s) => {
                const p = s.points.find((q) => q.x === hx);
                return p?.y != null ? (
                  <circle key={s.name} cx={sx(hx)} cy={sy(p.y)} r="4" fill={s.color} stroke="var(--surface-1)" strokeWidth="2" />
                ) : null;
              })}
            </g>
          )}
          <rect
            x={PAD.l}
            y={PAD.t}
            width={W - PAD.l - PAD.r}
            height={H - PAD.t - PAD.b}
            fill="transparent"
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
          />
        </svg>
        {hx != null && (
          <div
            className="pointer-events-none absolute top-2 rounded border border-[var(--hairline)] bg-[var(--surface-1)] px-2 py-1 text-xs shadow"
            style={{ left: `${Math.min(70, (sx(hx) / W) * 100)}%` }}
          >
            <div className="mb-0.5 text-[var(--text-secondary)]">
              {xLabel} = {xFmt(hx)}
            </div>
            {series.map((s) => {
              const p = s.points.find((q) => q.x === hx);
              return (
                <div key={s.name} className="flex items-center gap-2">
                  <svg width="12" height="4" aria-hidden>
                    <line x1="0" y1="2" x2="12" y2="2" stroke={s.color} strokeWidth="2" />
                  </svg>
                  <strong className="num">{p?.y != null ? yFmt(p.y) : "–"}</strong>
                  <span className="text-[var(--text-secondary)]">{s.name}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </figure>
  );
}
