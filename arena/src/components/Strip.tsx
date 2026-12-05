import { msShort } from "../lib/format";
import type { LadderStep, Workload } from "../lib/types";

/**
 * Every measured record for one chip, at every batch size tried, placed by its
 * time to first token against the workload's deadline line. Filled marks were
 * on time on both bounds; outlined marks were late on at least one. Marks past
 * twice the deadline sit at the right edge.
 */
export function Strip({ ladder, w, chosen, label }: { ladder: LadderStep[]; w: Workload; chosen?: number; label: string }) {
  const dl = w.ttft_ms!;
  const max = dl * 2;
  const W = 100;
  const x = (t: number) => Math.min(t, max) / max * W;
  const recs = ladder.flatMap((s) => s.records.map((r) => ({ ...r, chosen: s.batch === chosen })));
  const late = recs.filter((r) => !r.on_time).length;
  return (
    <figure className="strip">
      <span className="strip__dl">deadline {dl} ms</span>
      <svg viewBox="0 0 100 14" preserveAspectRatio="none" role="img"
        aria-label={`${label}: ${recs.length} records, ${recs.length - late} on time, ${late} late`}>
        <rect x="0" y="0" width={x(dl)} height="14" className="strip__zone" />
        <line x1={x(dl)} x2={x(dl)} y1="0" y2="14" className="strip__deadline" />
        {recs.map((r) => (
          <a key={r.line} href={r.url} target="_blank" rel="noreferrer">
            <title>{`Line ${r.line}: batch ${r.batch}, first token ${msShort(r.ttft_ms)} ms, ${r.tpot_ms.toFixed(1)} ms per token, ${r.on_time ? "on time" : "late"}`}</title>
            <rect
              x={x(r.ttft_ms) - 0.6}
              y={r.chosen ? 2 : 4.5}
              width="1.2"
              height={r.chosen ? 10 : 5}
              className={`strip__mark${r.on_time ? " strip__mark--on" : ""}${r.chosen ? " strip__mark--chosen" : ""}`}
            />
          </a>
        ))}
      </svg>
      <figcaption className="strip__cap">
        <span>{recs.length - late} on time</span>
        <span>{late} late</span>
        <span className="strip__end">{2 * dl} ms+</span>
      </figcaption>
    </figure>
  );
}
