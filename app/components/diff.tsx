import type { Op } from "../lib/api";

/** Render `hyp` against `ref` using Levenshtein opcodes (ref -> hyp, raw text). */
export function Diff({ ref_, hyp, ops }: { ref_: string; hyp: string; ops: Op[] | null }) {
  if (!ops) return <span>{hyp}</span>;
  return (
    <span className="whitespace-pre-wrap">
      {ops.map(([tag, s0, s1, d0, d1], i) => {
        if (tag === "equal") return <span key={i}>{hyp.slice(d0, d1)}</span>;
        if (tag === "insert")
          return (
            <ins key={i} className="bg-[var(--diff-bad-bg)] text-[var(--diff-bad)] no-underline" title="余計な文字">
              {hyp.slice(d0, d1)}
            </ins>
          );
        if (tag === "delete")
          return (
            <del key={i} className="text-[var(--diff-bad)] opacity-70" title="欠けた文字（正解側）">
              {ref_.slice(s0, s1)}
            </del>
          );
        return (
          <mark
            key={i}
            className="bg-[var(--diff-bad-bg)] text-[var(--diff-bad)]"
            title={`正解: ${ref_.slice(s0, s1)}`}
          >
            {hyp.slice(d0, d1)}
          </mark>
        );
      })}
    </span>
  );
}
