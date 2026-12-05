import { msShort, usd } from "../lib/format";
import type { Workload } from "../lib/types";

/**
 * Cost against time to first token for every measured chip at every batch
 * size, one workload. The deadline is the vertical line; the shaded side
 * meets it. The dashed line joins the cheapest point at each speed among the
 * points that meet both deadlines. Only the chip being viewed is drawn in ink.
 */
export function Frontier({ w, silicon }: { w: Workload; silicon: string }) {
  const rows = [...w.ranked, ...w.unranked].filter((r) => r.precision === w.ranked[0]?.precision && r.ladder);
  const pts = rows.flatMap((r) =>
    r.ladder!.map((s) => {
      const slow = s.records.reduce((a, b) => (b.ttft_ms > a.ttft_ms ? b : a));
      return { chip: r.silicon, batch: s.batch, ttft: slow.ttft_ms, cost: s.cost, meets: s.meets };
    }),
  );
  if (!pts.length) return null;
  const W = 560, H = 240, L = 48, R = 12, T = 12, B = 34;
  const lo = Math.log10(Math.min(...pts.map((p) => p.ttft)) * 0.8);
  const hi = Math.log10(Math.max(...pts.map((p) => p.ttft)) * 1.2);
  const cmax = Math.max(...pts.map((p) => p.cost)) * 1.08;
  const x = (t: number) => L + ((Math.log10(t) - lo) / (hi - lo)) * (W - L - R);
  const y = (c: number) => T + (1 - c / cmax) * (H - T - B);
  const dl = w.ttft_ms!;
  const ticks = [30, 100, 300, 1000, 3000, 10000].filter((t) => Math.log10(t) > lo && Math.log10(t) < hi);
  const yTicks = [0, cmax / 2, cmax].map((c) => +c.toPrecision(2));
  let best = Infinity;
  const frontier = pts
    .filter((p) => p.meets)
    .sort((a, b) => a.ttft - b.ttft)
    .filter((p) => (p.cost < best ? ((best = p.cost), true) : false));
  return (
    <figure className="frontier">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Cost against first-token time for ${w.title}, ${silicon} highlighted`}>
        <rect x={L} y={T} width={Math.max(0, x(dl) - L)} height={H - T - B} className="frontier__zone" />
        {yTicks.map((c) => (
          <g key={c}>
            <line x1={L} x2={W - R} y1={y(c)} y2={y(c)} className="frontier__grid" />
            <text x={L - 6} y={y(c) + 3} textAnchor="end" className="frontier__tick">{usd(c)}</text>
          </g>
        ))}
        {ticks.map((t) => (
          <text key={t} x={x(t)} y={H - B + 16} textAnchor="middle" className="frontier__tick">
            {t >= 1000 ? `${t / 1000} s` : `${t} ms`}
          </text>
        ))}
        <line x1={x(dl)} x2={x(dl)} y1={T} y2={H - B} className="frontier__deadline" />
        <text x={x(dl) + 4} y={T + 10} className="frontier__label">deadline {msShort(dl)} ms</text>
        <polyline points={frontier.map((p) => `${x(p.ttft)},${y(p.cost)}`).join(" ")} className="frontier__line" />
        {pts.filter((p) => p.chip !== silicon).map((p) => (
          <circle key={`${p.chip}-${p.batch}`} cx={x(p.ttft)} cy={y(p.cost)} r="3" className="frontier__pt" />
        ))}
        {pts.filter((p) => p.chip === silicon).map((p) => (
          <g key={`me-${p.batch}`}>
            <circle cx={x(p.ttft)} cy={y(p.cost)} r="4.5" className={`frontier__me${p.meets ? "" : " frontier__me--late"}`} />
            <text x={x(p.ttft) + 7} y={y(p.cost) - 6} className="frontier__label">b{p.batch}</text>
          </g>
        ))}
        <text x={W - R} y={H - 4} textAnchor="end" className="frontier__axis">time to first token, log scale</text>
        <text x={L} y={H - 4} className="frontier__stamp">Reckon Research · Chip Arena</text>
      </svg>
      <figcaption>
        Each point is one batch size, from the slower of its two records. {silicon} in ink, labeled by batch; other chips
        in gray. Dashed: the cheapest point at each speed among those that meet both deadlines.
      </figcaption>
    </figure>
  );
}
