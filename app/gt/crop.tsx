"use client";

import { api, type PageInfo } from "../lib/api";

export function Crop({ pageId, page, bbox, maxH = 104 }: { pageId: number; page: Pick<PageInfo, "width" | "height">; bbox: number[]; maxH?: number }) {
  // enlarged view of the selected line, padded a little; the SVG viewBox fits it to the slot (max 8x)
  const pad = Math.max(4, (bbox[3] - bbox[1]) * 0.25);
  const x0 = Math.max(0, bbox[0] - pad);
  const y0 = Math.max(0, bbox[1] - pad);
  const x1 = Math.min(page.width, bbox[2] + pad);
  const y1 = Math.min(page.height, bbox[3] + pad);
  const w = x1 - x0;
  const h = y1 - y0;
  if (w <= 0 || h <= 0) return null;
  return (
    <svg
      viewBox={`${x0} ${y0} ${w} ${h}`}
      preserveAspectRatio="xMidYMid meet"
      className="block h-full w-full p-1"
      style={{ maxHeight: maxH, maxWidth: w * 8, imageRendering: Math.min(maxH / h, 8) > 2 ? "pixelated" : "auto" }}
    >
      <image href={api.imageUrl(pageId)} x={0} y={0} width={page.width} height={page.height} />
    </svg>
  );
}

/** Scroll the zoomable image pane (and the window, if needed) so that `bbox` sits in view, centred. */
export function scrollToBox(pane: HTMLElement | null, page: Pick<PageInfo, "width">, bbox: number[] | null | undefined) {
  if (!pane || !bbox) return;
  const inner = pane.firstElementChild as HTMLElement | null;
  if (!inner) return;
  const k = inner.clientWidth / page.width;
  const cx = ((bbox[0] + bbox[2]) / 2) * k;
  const cy = ((bbox[1] + bbox[3]) / 2) * k;
  pane.scrollTo({ left: cx - pane.clientWidth / 2, top: cy - pane.clientHeight / 2, behavior: "smooth" });
  const r = pane.getBoundingClientRect();
  if (r.top < 0 || r.bottom > window.innerHeight) pane.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
