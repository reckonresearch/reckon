// The page ranks in the browser; tools/gen_arena_data.py ranks in Python and
// writes test/fixtures/boards.json. Every board there must come out the same.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { baseContext } from "../src/lib/data";
import { computeBoard } from "../src/lib/engine";
import type { EstimateTable, Row, Spec } from "../src/lib/types";

interface PyRow {
  cell: string;
  feasible: boolean;
  why: string | null;
  batch: number;
  cost: number;
  cost_low: number;
  ttft_ms: number;
  tpot_ms: number;
  lines: number[];
  rank: number | null;
  premium: number | null;
  rank_range: [number, number] | null;
}
interface PyBoard {
  spec: { model: string; prompt: number; output: number; max_batch: number; ttft_ms: number; tpot_ms: number };
  at: { prompt: number; output: number } | null;
  ranked: PyRow[];
  unranked: PyRow[];
  estimates: { silicon: string; batch: number | null; feasible: boolean; cost: number | null }[];
  not_run: string[];
  picks: Record<string, string | number> | null;
}

const boards: PyBoard[] = JSON.parse(readFileSync(new URL("./fixtures/boards.json", import.meta.url), "utf8"));
const grid: EstimateTable = JSON.parse(readFileSync(new URL("../public/estimates.json", import.meta.url), "utf8"));
const r4 = (x: number | undefined | null) => (x == null ? null : Math.round(x * 1e4) / 1e4);

const project = (r: Row): PyRow => ({
  cell: r.cell!,
  feasible: r.feasible,
  why: r.why ?? null,
  batch: r.batch!,
  cost: r4(r.cost)!,
  cost_low: r4(r.cost_low)!,
  ttft_ms: r4(r.ttft_ms)!,
  tpot_ms: r4(r.tpot_ms)!,
  lines: r.records!.map((x) => x.line),
  rank: r.rank ?? null,
  premium: r4(r.premium),
  rank_range: r.rank_range ?? null,
});

describe("the page ranks exactly as the generator does", () => {
  it("has boards to check", () => expect(boards.length).toBeGreaterThan(20));
  for (const b of boards) {
    const s = b.spec;
    const name = `${s.model} ${s.prompt}/${s.output} batch<=${s.max_batch} ttft ${s.ttft_ms} tpot ${s.tpot_ms}`;
    it(name, () => {
      const spec: Spec = { id: "custom", model: s.model, prompt_tokens: s.prompt, output_tokens: s.output, max_batch: s.max_batch, ttft_ms: s.ttft_ms, tpot_ms: s.tpot_ms };
      const w = computeBoard({ ...baseContext, estimates: grid }, spec);
      expect(w.at).toEqual(b.at);
      expect(w.ranked.map(project)).toEqual(b.ranked);
      expect(w.unranked.map(project)).toEqual(b.unranked);
      expect(w.estimates!.map((e) => ({ silicon: e.silicon, batch: e.batch ?? null, feasible: e.feasible, cost: e.cost ?? null }))).toEqual(b.estimates);
      expect(w.not_run).toEqual(b.not_run);
      expect(w.picks).toEqual(b.picks);
    });
  }
});
