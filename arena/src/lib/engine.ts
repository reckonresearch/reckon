// The ranking, computed on the page so a visitor can move the deadlines. Every
// rule here mirrors tools/gen_arena_data.py, and test/engine.test.ts checks the
// two agree on every preset and on a spread of other deadlines.

import type { At, Cell, Chip, EstimateStep, EstimateTable, LadderStep, Picks, Preset, RecordRef, Row, Spec, Workload } from "./types";

export interface Context {
  cells: Cell[];
  chips: Record<string, Chip>;
  presets: Preset[];
  batches: number[];
  qualityFloor: string;
  snapFactor: number;
  /** berth's estimates for this spec's lengths, or null while they load. */
  estimates: EstimateTable | null;
}

const ld = (a: number, b: number) => Math.abs(Math.log(a / b));
const r9 = (x: number) => Math.round(x * 1e9) / 1e9;
const r4 = (x: number) => Math.round(x * 1e4) / 1e4;

export const costPerM = (priceHr: number, devices: number, batch: number, tpotMs: number) =>
  ((devices * priceHr) / ((batch / (tpotMs / 1000)) * 3600)) * 1e6;

/**
 * The measured lengths a spec is read at. Exact (within 8 tokens, since runs
 * record the same setting as 512, 513 or 514) or the nearest measured setting
 * whose prompt and output lengths are each within the snap factor. Otherwise
 * null: nothing measured is close enough, and the board shows estimates only.
 */
export function snap(spec: Spec, cells: Cell[], factor: number): At | null {
  const seen = new Set<string>();
  const pairs: [number, number][] = [];
  for (const c of cells) {
    if (c.model !== spec.model) continue;
    for (const r of c.records) {
      const k = `${r[2]}|${r[3]}`;
      if (!seen.has(k)) {
        seen.add(k);
        pairs.push([r[2], r[3]]);
      }
    }
  }
  if (!pairs.length) return null;
  if (pairs.some(([p, o]) => Math.abs(p - spec.prompt_tokens) <= 8 && o === spec.output_tokens))
    return { prompt: spec.prompt_tokens, output: spec.output_tokens };
  const lim = Math.log(factor) + 1e-9;
  const near = pairs.filter(([p, o]) => ld(p, spec.prompt_tokens) <= lim && ld(o, spec.output_tokens) <= lim);
  if (!near.length) return null;
  const key = ([p, o]: [number, number]) => [r9(ld(p, spec.prompt_tokens)), r9(ld(o, spec.output_tokens)), -p, -o];
  const best = near.reduce((a, b) => {
    const ka = key(a), kb = key(b);
    for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return kb[i] < ka[i] ? b : a;
    return a;
  });
  const prompt = Math.min(...pairs.filter(([p, o]) => o === best[1] && Math.abs(p - best[0]) <= 8).map(([p]) => p));
  return { prompt, output: best[1] };
}

export const isExact = (spec: Spec, at: At | null) =>
  !!at && at.prompt === spec.prompt_tokens && at.output === spec.output_tokens;

/** The command that prints a measured row's arithmetic, record by record. */
export function explainCommand(spec: Spec, cell: string, presets: Preset[]): string {
  const base = presets.find((p) => p.id === spec.id);
  const parts = [`python3 tools/gen_arena_data.py --explain ${base ? base.id : "custom"} --cell ${cell}`];
  const flags: [string, number | string, number | string | undefined][] = [
    ["--model", spec.model, base?.model],
    ["--prompt", spec.prompt_tokens, base?.prompt_tokens],
    ["--output", spec.output_tokens, base?.output_tokens],
    ["--max-batch", spec.max_batch, base?.max_batch],
    ["--ttft", spec.ttft_ms, base?.ttft_ms],
    ["--tpot", spec.tpot_ms, base?.tpot_ms],
  ];
  for (const [flag, v, d] of flags) if (v !== d) parts.push(`${flag} ${v}`);
  return parts.join(" ");
}

function label(ctx: Context, c: Cell) {
  const name = ctx.chips[c.silicon]?.name ?? c.silicon;
  return c.precision === ctx.qualityFloor ? name : `${name}, ${c.precision}`;
}

function fmtMs(x: number) {
  return x.toFixed(0);
}

export function measuredRow(ctx: Context, cell: Cell, spec: Spec, at: At): Row | null {
  const chip = ctx.chips[cell.silicon];
  const price = chip.price.usd_per_hr;
  const tried: (LadderStep & { ttft: number; tpot: number; tps: number; costLow: number })[] = [];
  for (const b of ctx.batches) {
    if (b > spec.max_batch) continue;
    const recs = cell.records.filter((r) => r[1] === b && r[3] === at.output && Math.abs(r[2] - at.prompt) <= 8);
    if (!recs.length) continue;
    const slowTtft = Math.max(...recs.map((r) => r[4]));
    const slowTpot = Math.max(...recs.map((r) => r[5]));
    const fastTpot = Math.min(...recs.map((r) => r[5]));
    const records: RecordRef[] = recs.map((r) => ({
      line: r[0],
      url: `${cell.url}#L${r[0]}`,
      batch: r[1],
      prompt_tokens: r[2],
      output_tokens: r[3],
      ttft_ms: r[4],
      tpot_ms: r[5],
      on_time: r[4] <= spec.ttft_ms && r[5] <= spec.tpot_ms,
    }));
    tried.push({
      batch: b,
      ttft: slowTtft,
      tpot: slowTpot,
      tps: b / (slowTpot / 1000),
      cost: costPerM(price, 1, b, slowTpot),
      costLow: costPerM(price, 1, b, fastTpot),
      meets: slowTtft <= spec.ttft_ms && slowTpot <= spec.tpot_ms,
      records,
    });
  }
  if (!tried.length) return null;
  const meeting = tried.filter((t) => t.meets);
  const chosen = meeting.length ? meeting.reduce((a, b) => (b.cost < a.cost ? b : a)) : tried[0];
  let why: Row["why"] = null;
  let reason: string | null = null;
  if (cell.precision !== ctx.qualityFloor) {
    why = "quality";
    reason = `Runs ${cell.precision} weights. The declared quality floor is ${ctx.qualityFloor}, and quality was not measured.`;
  } else if (!meeting.length) {
    why = "deadline";
    const t = tried[0]; // the lowest batch is the fastest this chip gets
    const misses: string[] = [];
    if (t.ttft > spec.ttft_ms) misses.push(`first token ${fmtMs(t.ttft)} ms against ${spec.ttft_ms} ms`);
    if (t.tpot > spec.tpot_ms) misses.push(`${t.tpot.toFixed(1)} ms per token against ${spec.tpot_ms} ms`);
    reason = `Cannot meet this deadline even at batch ${t.batch}: ${misses.join(" and ")}.`;
  }
  const cheapestAny = tried.reduce((a, b) => (b.cost < a.cost ? b : a));
  return {
    silicon: cell.silicon,
    cell: cell.cell,
    label: label(ctx, cell),
    vendor: chip.vendor,
    provenance: "measured",
    precision: cell.precision,
    identity: cell.identity,
    price_hr: price,
    devices: 1,
    feasible: why === null,
    why,
    reason,
    batch: chosen.batch,
    cost: chosen.cost,
    cost_low: chosen.costLow,
    ttft_ms: chosen.ttft,
    tpot_ms: chosen.tpot,
    tokens_per_s: chosen.tps,
    records: chosen.records,
    ladder: tried.map((t) => ({ batch: t.batch, meets: t.meets, cost: t.cost, records: t.records })),
    unconstrained: { batch: cheapestAny.batch, cost: cheapestAny.cost },
    command: explainCommand(spec, cell.cell, ctx.presets),
  };
}

/** The batch an estimate row shows: the cheapest berth predicts meets both
 * deadlines, else the cheapest of those that fit. */
export function estimatePick(ladder: EstimateStep[], spec: Spec): { step: NonNullable<EstimateStep>; meets: boolean } | null {
  let best: { step: NonNullable<EstimateStep>; meets: boolean } | null = null;
  for (const step of ladder) {
    if (!step || step[0] > spec.max_batch) continue;
    const meets = step[2] <= spec.ttft_ms && step[3] <= spec.tpot_ms;
    if (!best || (meets && !best.meets) || (meets === best.meets && step[5] < best.step[5])) best = { step, meets };
  }
  return best;
}

export function estimateRow(ctx: Context, silicon: string, spec: Spec, ladder: EstimateStep[]): Row {
  const chip = ctx.chips[silicon];
  const base = { silicon, label: chip.name, vendor: chip.vendor, provenance: "estimate" as const, price_hr: chip.price.usd_per_hr };
  const pick = estimatePick(ladder, spec);
  if (!pick)
    return {
      ...base,
      feasible: false,
      why: "no-fit",
      reason: "berth finds no layout of eight devices or fewer that holds this model and context.",
    };
  const [b, devices, ttft, tpot, tps, cost] = pick.step;
  const price = chip.price.basis === "quote" ? ` --price-hr ${chip.price.usd_per_hr}` : "";
  return {
    ...base,
    devices,
    batch: b,
    feasible: pick.meets,
    why: pick.meets ? null : "deadline",
    reason: pick.meets ? null : "berth predicts it misses this deadline.",
    cost,
    ttft_ms: ttft,
    tpot_ms: tpot,
    tokens_per_s: tps,
    command: `berth estimate --model ${spec.model} --silicon ${silicon} --batch ${b} --prompt ${spec.prompt_tokens} --output ${spec.output_tokens}${price} --json`,
  };
}

/** The ranks each chip could hold, given its cost range from two records. */
function rankRanges(rows: Row[]) {
  for (const r of rows) {
    const lo = r.cost_low!, hi = r.cost!;
    const surely = rows.filter((o) => o !== r && o.cost! < lo).length;
    const maybe = rows.filter((o) => o !== r && o.cost_low! < hi).length;
    r.rank_range = [surely + 1, maybe + 1];
  }
}

export const estimateKey = (spec: Spec) => `${spec.model}|${spec.prompt_tokens}|${spec.output_tokens}`;

export function computeBoard(ctx: Context, spec: Spec): Workload {
  const preset = ctx.presets.find((p) => p.id === spec.id) ?? null;
  const at = snap(spec, ctx.cells, ctx.snapFactor);
  const mine = ctx.cells.filter((c) => c.model === spec.model);
  const measured = at ? mine.map((c) => measuredRow(ctx, c, spec, at)).filter((r): r is Row => !!r) : [];
  const ranked = measured.filter((m) => m.feasible).sort((a, b) => a.cost! - b.cost!);
  ranked.forEach((r, i) => {
    r.rank = i + 1;
    r.premium = r.cost! / ranked[0].cost!;
  });
  rankRanges(ranked);
  const unranked = measured.filter((m) => !m.feasible).sort((a, b) => a.cost! - b.cost!);
  const have = new Set(measured.filter((m) => m.precision === ctx.qualityFloor).map((m) => m.silicon));
  const all = Object.keys(ctx.chips);
  const table = ctx.estimates?.[estimateKey(spec)];
  let estimates: Row[] | null = null;
  if (ctx.estimates) {
    estimates = table
      ? all.filter((s) => !have.has(s) && table[s]).map((s) => estimateRow(ctx, s, spec, table[s]))
      : [];
    estimates.sort((a, b) => Number(!a.feasible) - Number(!b.feasible) || (a.cost ?? 1e9) - (b.cost ?? 1e9));
  }
  const floor = measured.filter((m) => m.precision === ctx.qualityFloor);
  let picks: Picks | null = null;
  if (ranked.length) {
    const fastest = ranked.reduce((a, b) => (b.tpot_ms! < a.tpot_ms! ? b : a));
    const overall = floor.reduce((a, b) => (b.unconstrained!.cost < a.unconstrained!.cost ? b : a));
    picks = {
      cheapest: ranked[0].silicon,
      fastest: fastest.silicon,
      overall: overall.silicon,
      overall_batch: overall.unconstrained!.batch,
      overall_cost: r4(overall.unconstrained!.cost),
    };
  }
  return {
    ...spec,
    title: preset?.title ?? "Custom workload",
    question: preset?.question ?? "Which chip is cheapest for this workload?",
    blurb: preset?.blurb ?? "Your own model, lengths and deadlines.",
    preset,
    at,
    ranked,
    unranked,
    estimates,
    not_run: all.filter((s) => !have.has(s)).sort(),
    picks,
    runs: mine.reduce((n, c) => n + c.records.length, 0),
  };
}

/** True when a spec carries a preset's declared deadlines unchanged. */
export const atPresetDeadlines = (w: Workload) =>
  !!w.preset && w.preset.ttft_ms === w.ttft_ms && w.preset.tpot_ms === w.tpot_ms;
