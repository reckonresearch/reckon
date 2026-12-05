// Every screen renders from the real data, and its copy keeps the rules: no em
// dashes, product names in lowercase, no placement words, and a provenance tag
// beside the figures.
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Leaderboard } from "../src/components/Leaderboard";
import { WorkloadForm } from "../src/components/WorkloadForm";
import { chips, data, presetBoard } from "../src/lib/data";
import { ChipPage } from "../src/pages/Chip";
import { Chips } from "../src/pages/Chips";
import { Disclosure } from "../src/pages/Disclosure";
import { Changes, Method } from "../src/pages/Method";
import { Records } from "../src/pages/Records";
import { Result } from "../src/pages/Result";

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const pages: [string, () => React.ReactElement][] = [
  ...data.presets.map((p) => [`board ${p.id}`, () => <Leaderboard current={presetBoard(p.id)} />] as [string, () => React.ReactElement]),
  ["form", () => <WorkloadForm current={presetBoard("voice-agent")} />],
  ["run form", () => <WorkloadForm current={presetBoard("voice-agent")} full />],
  ...data.presets.map((p) => [`result ${p.id}`, () => <Result id={p.id} params={{}} />] as [string, () => React.ReactElement]),
  ["result custom", () => <Result id="custom" params={{ m: "qwen3-30b-a3b", p: "2048", o: "256", b: "16", ttft: "1000", tpot: "40" }} />],
  ["result unknown", () => <Result id="nope" params={{}} />],
  ...Object.keys(chips).map((s) => [`chip ${s}`, () => <ChipPage silicon={s} />] as [string, () => React.ReactElement]),
  ["chips", () => <Chips />],
  ["records", () => <Records params={{}} />],
  ["method", () => <Method />],
  ["changes", () => <Changes />],
  ["contributors", () => <Disclosure kind="contributors" />],
  ["customers", () => <Disclosure kind="customers" />],
];

describe("every screen", () => {
  for (const [name, el] of pages) {
    it(`${name} renders and keeps the copy rules`, () => {
      const html = renderToString(el());
      const t = text(html);
      expect(t.trim().length).toBeGreaterThan(30);
      expect(t).not.toMatch(/—/);
      expect(t).not.toMatch(/\b(Berth|Sounding|Pilot)\b/);
      expect(t).not.toMatch(/\b(sponsored|featured|recommended)\b/i);
      expect(t).not.toMatch(/\b(NaN|undefined|Infinity)\b/);
    });
  }

  it("tags every ranked figure on a board as measured", () => {
    const w = presetBoard("voice-agent");
    const html = renderToString(<Leaderboard current={w} />);
    expect((html.match(/prov--measured/g) ?? []).length).toBeGreaterThanOrEqual(w.ranked.length + w.unranked.length);
  });

  it("shows the preview label while a ranked chip's identity is operator reported", () => {
    const w = presetBoard("voice-agent");
    expect(w.ranked.some((r) => r.identity === "self_reported")).toBe(true);
    expect(renderToString(<Leaderboard current={w} />)).toContain("Preview: results may change");
  });

  it("labels list prices as not quotes and shows availability beside quotes", () => {
    const html = text(renderToString(<Chips />));
    expect(html).toContain("list price, not a quote");
    expect(html).toContain("out of capacity");
  });

  it("states the customer count and the new first rule", () => {
    const html = text(renderToString(<Disclosure kind="customers" />));
    expect(html).toContain("The number of private evaluations in progress is published here. A customer is named once its hardware is public.");
    expect(html).toMatch(/Private evaluations in progress\s+0/);
  });

  it("has no Measured column on the board", () => {
    expect(text(renderToString(<Leaderboard current={presetBoard("voice-agent")} />))).not.toMatch(/\bMeasured\s+\+/);
  });
});
