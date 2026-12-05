// The edges the build pass was asked to check: an empty corpus, a workload no
// chip can meet, a single-chip result, a very long chip name, and the inputs a
// link or an uploaded file can carry.
import { describe, expect, it } from "vitest";
import config from "../arena.config.json";
import { baseContext, cells, chips, data, finding, presetBoard, specFromParams, specQuery } from "../src/lib/data";
import { computeBoard, costPerM, explainCommand, snap } from "../src/lib/engine";
import { parse } from "../src/lib/route";
import { recordDocument, shareSvg, wrap } from "../src/lib/share";
import { nearestOption, parseTrace } from "../src/lib/trace";
import type { Spec } from "../src/lib/types";
import { allRecords, filterRecords, toCsv } from "../src/pages/Records";

const ctx = { ...baseContext, estimates: data.estimates };
const p0 = data.presets[0];
const voice: Spec = { id: p0.id, model: p0.model, prompt_tokens: p0.prompt_tokens, output_tokens: p0.output_tokens, max_batch: p0.max_batch, ttft_ms: p0.ttft_ms, tpot_ms: p0.tpot_ms };
const custom = (p: Partial<Spec>): Spec => ({ ...voice, id: "custom", ...p });

describe("edges", () => {
  it("an empty corpus ranks nothing and says no chip has been measured", () => {
    const w = computeBoard({ ...ctx, cells: [] }, voice);
    expect(w.at).toBeNull();
    expect(w.ranked).toEqual([]);
    expect(w.unranked).toEqual([]);
    expect(w.picks).toBeNull();
    expect(w.not_run).toHaveLength(Object.keys(chips).length);
    expect(finding(w)).toMatch(/No chip has been measured running llama3-8b/);
  });

  it("a deadline no chip can meet leaves every chip unranked with its reason", () => {
    const w = computeBoard(ctx, { ...voice, ttft_ms: 1 });
    expect(w.ranked).toEqual([]);
    expect(w.unranked.length).toBeGreaterThan(0);
    for (const r of w.unranked) expect(r.reason).toMatch(/^(Cannot meet this deadline even at batch 1: first token|Runs fp8)/);
    expect(finding(w)).toBe("No measured chip meets this deadline.");
  });

  it("a single-chip result names the one chip", () => {
    const w = computeBoard(ctx, custom({ model: "qwen3-30b-a3b", prompt_tokens: 2048, output_tokens: 256, max_batch: 16, ttft_ms: 1000, tpot_ms: 40 }));
    expect(w.ranked).toHaveLength(1);
    expect(w.ranked[0].rank_range).toEqual([1, 1]);
    expect(finding(w)).toMatch(/^NVIDIA A100 80GB is the only measured chip/);
  });

  it("a very long chip name passes through to every label unchanged", () => {
    const long = "Experimental Accelerator With An Exceptionally Long Marketing Name Ultra 2000";
    const w = computeBoard({ ...ctx, chips: { ...chips, mi300x: { ...chips.mi300x, name: long } } }, voice);
    expect(w.ranked[0].label).toBe(long);
    expect(finding(w)).toContain(long);
    expect(shareSvg(w, "https://x")).toContain(long);
  });

  it("an agentic workload with no measured setting near it ranks nothing", () => {
    const w = presetBoard("agentic-long-context");
    expect(w.at).toBeNull();
    expect(w.ranked).toEqual([]);
    expect(w.estimates!.length).toBeGreaterThan(0);
    expect(w.estimates!.every((e) => e.provenance === "estimate" && e.rank === undefined)).toBe(true);
  });
});

describe("snapping a custom workload", () => {
  it("keeps a preset's own lengths", () => expect(snap(voice, cells, 2)).toEqual({ prompt: 512, output: 128 }));
  it("moves 4,096 prompt tokens to the 7,681-token setting, the nearest within a factor of two", () =>
    expect(snap(custom({ prompt_tokens: 4096 }), cells, 2)).toEqual({ prompt: 7681, output: 128 }));
  it("does not move 16,384 prompt tokens, more than twice the longest measured", () =>
    expect(snap(custom({ prompt_tokens: 16384 }), cells, 2)).toBeNull());
  it("does not move 1,024 output tokens", () => expect(snap(custom({ output_tokens: 1024 }), cells, 2)).toBeNull());
  it("never moves across models", () => expect(snap(custom({ model: "llama3-70b" }), cells, 2)).toBeNull());
});

describe("ranking", () => {
  it("orders by cost alone and ranks only measured rows at the quality floor", () => {
    for (const p of data.presets) {
      const w = presetBoard(p.id);
      const costs = w.ranked.map((r) => r.cost!);
      expect(costs).toEqual([...costs].sort((a, b) => a - b));
      expect(w.ranked.every((r) => r.provenance === "measured" && r.precision === "bf16" && r.feasible)).toBe(true);
    }
  });
  it("uses berth's cost formula", () => expect(costPerM(2.39, 1, 8, 5.9)).toBeCloseTo((2.39 / ((8 / 0.0059) * 3600)) * 1e6, 10));
  it("prices a quoted chip at its quote", () => {
    const w = presetBoard("voice-agent");
    const h = w.ranked.find((r) => r.silicon === "h100-pcie")!;
    expect(chips["h100-pcie"].price.basis).toBe("quote");
    expect(h.price_hr).toBe(chips["h100-pcie"].price.usd_per_hr);
  });
  it("writes a reproduce command with only the flags that differ from the preset", () => {
    expect(explainCommand(voice, "l40s_llama3-8b", data.presets)).toBe("python3 tools/gen_arena_data.py --explain voice-agent --cell l40s_llama3-8b");
    expect(explainCommand({ ...voice, tpot_ms: 10 }, "l40s_llama3-8b", data.presets)).toMatch(/--tpot 10$/);
  });
});

describe("links", () => {
  it("parses routes with a query", () => {
    expect(parse("#/w/voice-agent?ttft=300&tpot=10")).toEqual({ page: "home", workload: "voice-agent", params: { ttft: "300", tpot: "10" } });
    expect(parse("#/result/custom?m=llama3-8b")).toMatchObject({ page: "result", workload: "custom" });
    expect(parse("#/method/changes").page).toBe("changes");
    expect(parse("#/nonsense").page).toBe("home");
  });
  it("round-trips a custom spec through its link", () => {
    const s = custom({ model: "qwen3-30b-a3b", prompt_tokens: 2048, output_tokens: 256, max_batch: 16, ttft_ms: 1000, tpot_ms: 40 });
    const params = Object.fromEntries(new URLSearchParams(specQuery(s).slice(1)));
    expect(specFromParams("custom", params)!.spec).toEqual(s);
  });
  it("ignores and names values that do not parse", () => {
    const r = specFromParams("custom", { m: "gpt-x", p: "-5", ttft: "abc", tpot: "20" })!;
    expect(r.ignored).toEqual(["m=gpt-x", "p=-5", "ttft=abc"]);
    expect(r.spec.tpot_ms).toBe(20);
  });
  it("refuses an unknown preset", () => expect(specFromParams("batch-embedding", {})).toBeNull());
  it("keeps a preset link short when nothing changed", () => expect(specQuery(voice)).toBe(""));
});

describe("trace upload", () => {
  const models = data.meta.form.models;
  it("reads a sounding trace", () => {
    const text = cells[0].records
      .map((r) => JSON.stringify({ model_name: "llama3-8b", batch: r[1], avg_prompt_tokens: r[2], avg_output_tokens: r[3] }))
      .join("\n");
    const s = parseTrace(text, models);
    expect(s).toMatchObject({ requests: 60, model: "llama3-8b", max_batch: 32 });
  });
  it("reads CSV and API usage logs", () => {
    expect(parseTrace("prompt_tokens,completion_tokens\n100,10\n300,30\n200,20\n", models)).toMatchObject({ requests: 3, prompt_median: 200, output_median: 20 });
    expect(parseTrace('{"usage":{"prompt_tokens":900,"completion_tokens":90}}', models)).toMatchObject({ requests: 1, prompt_median: 900 });
  });
  it("explains a file it cannot read", () => {
    expect(parseTrace("", models)).toHaveProperty("error");
    expect(parseTrace("a,b\n1,2\n", models)).toHaveProperty("error");
  });
  it("snaps to the nearest length the form offers", () => expect(nearestOption(1800, data.meta.form.prompts)).toBe(2048));
});

describe("share and download", () => {
  it("escapes text in the share image", () => {
    const w = presetBoard("voice-agent");
    const svg = shareSvg({ ...w, title: "<script>" }, "https://example.test/#/r?a=1&b=2");
    expect(svg).not.toContain("<script>");
    expect(svg).toContain("&amp;b=2");
    expect(svg).toContain('width="1200" height="630"');
  });
  it("wraps long sentences", () => expect(wrap("a ".repeat(100), 10).every((l) => l.length <= 10)).toBe(true));
  it("puts every record behind a result in the download", () => {
    const w = presetBoard("voice-agent");
    const doc = recordDocument(w, "x");
    expect(doc.ranked[0].records!.every((r) => r.url.startsWith("https://github.com/"))).toBe(true);
    expect(doc.data_commit).toBe(data.meta.commit);
  });
  it("lists and filters every record", () => {
    expect(allRecords).toHaveLength(data.meta.counts.records);
    expect(filterRecords({ chip: "l40s" }).every((r) => r.silicon === "l40s")).toBe(true);
    expect(toCsv(allRecords).trim().split("\n")).toHaveLength(allRecords.length + 1);
  });
});

describe("disclosure", () => {
  it("publishes a whole-number count of private evaluations", () => {
    expect(Number.isInteger(config.private_evaluations_in_progress)).toBe(true);
    expect(config.private_evaluations_in_progress).toBeGreaterThanOrEqual(0);
  });
});
