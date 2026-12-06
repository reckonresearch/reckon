// Pass 2 follow-ups: the batch clause, the preview label on shared text and
// images, the availability line, the a100 note and the build date.
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Leaderboard } from "../src/components/Leaderboard";
import { availabilityText, baseContext, chips, data, finding, presetBoard, sentenceIsPreview } from "../src/lib/data";
import { computeBoard } from "../src/lib/engine";
import { shareSvg } from "../src/lib/share";
import type { Spec } from "../src/lib/types";
import { shareText } from "../src/pages/Result";

const p0 = data.presets[0];
const voice: Spec = { id: p0.id, model: p0.model, prompt_tokens: p0.prompt_tokens, output_tokens: p0.output_tokens, max_batch: p0.max_batch, ttft_ms: p0.ttft_ms, tpot_ms: p0.tpot_ms };
const board = (s: Partial<Spec>) => computeBoard({ ...baseContext, estimates: data.estimates }, { ...voice, ...s });

describe("the finding names a different batch", () => {
  it("says when the next cheapest meets the deadline only at batch 1", () => {
    const w = board({ tpot_ms: 10 });
    expect(w.ranked[0].batch).not.toBe(w.ranked[1].batch);
    expect(finding(w)).toMatch(/the next cheapest, which meets this deadline only at batch 1\.$/);
  });
  it("adds nothing when both run at the same batch", () => {
    const w = presetBoard("voice-agent");
    expect(w.ranked[0].batch).toBe(w.ranked[1].batch);
    expect(finding(w)).toMatch(/the next cheapest\.$/);
  });
});

describe("the preview label travels with what is shared", () => {
  it("is on the copied text and the image when a named chip is operator reported", () => {
    const w = presetBoard("voice-agent");
    expect(sentenceIsPreview(w)).toBe(true);
    expect(shareText(w, "https://x/#/r")).toBe("Preview: results may change. https://x/#/r");
    expect(shareSvg(w, "https://x")).toContain("PREVIEW: RESULTS MAY CHANGE");
  });
  it("is absent when every named chip's identity was read from the device", () => {
    const w = computeBoard(
      { ...baseContext, estimates: data.estimates, cells: baseContext.cells.map((c) => ({ ...c, identity: "captured" as const })) },
      voice,
    );
    expect(sentenceIsPreview(w)).toBe(false);
    expect(shareText(w, "u")).toBe("u");
    expect(shareSvg(w, "u")).not.toContain("PREVIEW");
  });
});

describe("availability", () => {
  it("counts ranked chips out of capacity and never changes the order", () => {
    const w = presetBoard("voice-agent");
    const out = w.ranked.filter((r) => chips[r.silicon].price.availability === "out of capacity").length;
    expect(availabilityText(w)).toBe(`${out} of ${w.ranked.length} ranked chips are out of capacity at the quoted provider, as quoted on Dec 5, 2026.`);
    const costs = w.ranked.map((r) => r.cost!);
    expect(costs).toEqual([...costs].sort((a, b) => a - b));
    expect(renderToString(<Leaderboard current={w} />)).toContain("out of capacity at the quoted provider, as quoted on Dec 5, 2026.");
  });
  it("is silent when no ranked chip has a quote", () => expect(availabilityText(presetBoard("agentic-long-context"))).toBeNull());
});

describe("prices and the build stamp", () => {
  it("links quotes to Runpod's public pricing page, except the MI300X, which is not on it", () => {
    for (const c of Object.values(chips))
      if (c.price.basis === "quote" && c.silicon !== "mi300x") expect(c.price.url).toBe("https://www.runpod.io/pricing");
    expect(chips.mi300x.price.url).toBe("https://console.runpod.io/");
    expect(chips.mi300x.price.note).toBe("read from the provider's console, which requires a login; not on the public price list.");
  });
  it("notes both A100 prices and that the measured variant was not recorded", () =>
    expect(chips["a100-80g"].price.note).toBe(
      "quoted as A100 SXM at $2.19; the PCIe version is $2.09; the measured unit's variant was not recorded.",
    ));
  it("stamps the data with a date, not a build time", () => expect(data.meta.built).toMatch(/^\d{4}-\d{2}-\d{2}$/));
});
