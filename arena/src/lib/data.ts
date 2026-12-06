// The frozen data, bundled with the page so the first paint carries every
// number and nothing shifts when it loads. Only berth's estimates for custom
// lengths load later, on demand, and they are never ranked.
import { useEffect, useMemo, useState } from "react";
import raw from "../data/arena.json";
import { computeBoard, estimateKey, type Context } from "./engine";
import { list, longDate, ratio, usd } from "./format";
import { query, type Params } from "./route";
import type { ArenaData, EstimateTable, Row, Spec, Workload } from "./types";

export const data = raw as unknown as ArenaData;
export const { meta, presets, chips, cells } = data;

export const presetById = (id: string) => presets.find((p) => p.id === id);

export const baseContext: Omit<Context, "estimates"> = {
  cells,
  chips,
  presets,
  batches: meta.batches,
  qualityFloor: meta.quality_floor,
  snapFactor: meta.snap_factor,
};

const MAX_TOKENS = 131072;
const posInt = (v: string, max: number) => (/^\d+$/.test(v) && +v >= 1 && +v <= max ? +v : null);
const posNum = (v: string, max: number) => (/^\d+(\.\d+)?$/.test(v) && +v > 0 && +v <= max ? +v : null);

/**
 * The spec a link describes. A preset takes only deadline overrides; a custom
 * spec takes every field. A value that does not parse is ignored and named,
 * so a mistyped link never shows a figure for a workload nobody asked about
 * without saying so.
 */
export function specFromParams(id: string | undefined, params: Params): { spec: Spec; ignored: string[] } | null {
  const preset = presetById(id ?? presets[0].id);
  if (!preset && id !== "custom") return null;
  const base = preset ?? presets[0];
  const spec: Spec = {
    id: preset ? preset.id : "custom",
    model: base.model,
    prompt_tokens: base.prompt_tokens,
    output_tokens: base.output_tokens,
    max_batch: base.max_batch,
    ttft_ms: base.ttft_ms,
    tpot_ms: base.tpot_ms,
  };
  const ignored: string[] = [];
  const take = <K extends keyof Spec>(k: string, field: K, parsed: Spec[K] | null) => {
    if (params[k] === undefined) return;
    if (parsed === null) ignored.push(`${k}=${params[k]}`);
    else spec[field] = parsed;
  };
  if (!preset) {
    take("m", "model", meta.form.models.includes(params.m) ? params.m : null);
    take("p", "prompt_tokens", posInt(params.p ?? "", MAX_TOKENS));
    take("o", "output_tokens", posInt(params.o ?? "", MAX_TOKENS));
    take("b", "max_batch", posInt(params.b ?? "", Math.max(...meta.batches)));
  }
  take("ttft", "ttft_ms", posNum(params.ttft ?? "", 600000));
  take("tpot", "tpot_ms", posNum(params.tpot ?? "", 60000));
  return { spec, ignored };
}

/** The query string for a spec: only what differs from its preset. */
export function specQuery(spec: Spec, extra: Record<string, string> = {}): string {
  const p = presetById(spec.id);
  if (p)
    return query({
      ttft: spec.ttft_ms !== p.ttft_ms || spec.tpot_ms !== p.tpot_ms ? spec.ttft_ms : undefined,
      tpot: spec.ttft_ms !== p.ttft_ms || spec.tpot_ms !== p.tpot_ms ? spec.tpot_ms : undefined,
      ...extra,
    });
  return query({
    m: spec.model,
    p: spec.prompt_tokens,
    o: spec.output_tokens,
    b: spec.max_batch,
    ttft: spec.ttft_ms,
    tpot: spec.tpot_ms,
    ...extra,
  });
}

/** A custom spec that matches a preset's model, lengths and batch limit is that preset. */
export function canonical(spec: Spec): Spec {
  const p = presets.find(
    (x) =>
      x.model === spec.model &&
      x.prompt_tokens === spec.prompt_tokens &&
      x.output_tokens === spec.output_tokens &&
      x.max_batch === spec.max_batch,
  );
  return p ? { ...spec, id: p.id } : { ...spec, id: "custom" };
}

let grid: Promise<EstimateTable> | null = null;
/** berth's estimates at every length the form offers, fetched once. */
export function loadGrid(): Promise<EstimateTable> {
  grid ??= fetch(new URL("estimates.json", document.baseURI)).then((r) => {
    if (!r.ok) throw new Error(`estimates.json: ${r.status}`);
    return r.json();
  });
  return grid;
}

/** The board for a spec. Estimates for preset lengths are bundled; others arrive later. */
export function useBoard(spec: Spec): Workload {
  const key = estimateKey(spec);
  const bundled = key in data.estimates;
  const [table, setTable] = useState<EstimateTable | null>(bundled ? data.estimates : null);
  useEffect(() => {
    if (bundled) {
      setTable(data.estimates);
      return;
    }
    let live = true;
    setTable(null);
    loadGrid()
      .then((g) => live && setTable(g))
      .catch(() => live && setTable({}));
    return () => {
      live = false;
    };
  }, [key, bundled]);
  return useMemo(() => computeBoard({ ...baseContext, estimates: table }, spec), [table, spec]);
}

/** A preset's board at its declared deadlines, from bundled data only. */
export const presetBoard = (id: string) => {
  const p = presetById(id)!;
  return computeBoard({ ...baseContext, estimates: data.estimates }, { ...p, id: p.id });
};

/**
 * When the second chip named in a sentence runs at a different batch than the
 * cheapest, the batch is part of the answer: it is why the chip costs more.
 */
export function batchClause(second: Row, first: Row): string {
  if (second.batch === first.batch || !second.ladder) return "";
  const meets = second.ladder.filter((s) => s.meets).map((s) => s.batch);
  const lowest = Math.min(...second.ladder.map((s) => s.batch));
  if (meets.length === 1 && meets[0] === lowest) return `, which meets this deadline only at batch ${second.batch}`;
  if (meets.every((b) => b <= second.batch!)) return `, which meets this deadline only at batch ${second.batch} or lower`;
  return `, which is cheapest at batch ${second.batch}`;
}

/** The chips a finding sentence names, cheapest first. */
export function sentenceRows(w: Workload): Row[] {
  if (!w.ranked.length) return [];
  const cheapest = w.ranked[0];
  if (w.ranked.length === 1) return [cheapest];
  const fastest = w.ranked.find((r) => r.silicon === w.picks!.fastest)!;
  return [cheapest, fastest.silicon === cheapest.silicon ? w.ranked[1] : fastest];
}

/** True when a chip named in the finding has operator-reported identity. */
export const sentenceIsPreview = (w: Workload) => sentenceRows(w).some((r) => r.identity === "self_reported");

/** The one sentence that opens a leaderboard or a result. Built from the data. */
export function finding(w: Workload): string {
  if (!w.at) {
    return w.runs > 0
      ? "No chip has been measured near these lengths yet. Estimates are shown on request and never ranked."
      : `No chip has been measured running ${w.model} yet. Estimates are shown on request and never ranked.`;
  }
  if (!w.ranked.length) {
    return w.unranked.length ? "No measured chip meets this deadline." : "No chip has been measured at this setting yet.";
  }
  const [cheapest, second] = sentenceRows(w);
  if (!second) {
    return `${cheapest.label} is the only measured chip that meets this deadline, at ${usd(cheapest.cost!)} per million served tokens.`;
  }
  const clause = batchClause(second, cheapest);
  if (cheapest.silicon === w.picks!.fastest) {
    return `${cheapest.label} is both the cheapest and the fastest chip that meets this deadline. It costs ${ratio(second.cost! / cheapest.cost!)} less than ${second.label}, the next cheapest${clause}.`;
  }
  return `The cheapest chip that meets this deadline, ${cheapest.label}, costs ${ratio(second.cost! / cheapest.cost!)} less than the fastest, ${second.label}${clause}.`;
}

/** "2 of 5 ranked chips are out of capacity at the quoted provider, as quoted on Dec 5, 2026." */
export function availabilityText(w: Workload): string | null {
  const quoted = w.ranked.filter((r) => chips[r.silicon]?.price.availability);
  if (!quoted.length) return null;
  const out = w.ranked.filter((r) => chips[r.silicon]?.price.availability === "out of capacity").length;
  const dates = [...new Set(quoted.map((r) => chips[r.silicon].price.date))].sort();
  const when =
    dates.length === 1 ? `as quoted on ${longDate(dates[0])}` : `as quoted between ${longDate(dates[0])} and ${longDate(dates[dates.length - 1])}`;
  return `${out} of ${w.ranked.length} ranked chips are out of capacity at the quoted provider, ${when}.`;
}

/** "First token within 300 ms, then 50 ms per output token." */
export function deadlineText(w: Spec): string {
  return `First token within ${w.ttft_ms} ms, then ${w.tpot_ms} ms per output token.`;
}

export function notRunText(w: Workload): string {
  return list(w.not_run.map((s) => chips[s]?.name ?? s));
}

/** Counts of quoted and list prices among the given chips. */
export function priceMix(silicons: string[]) {
  const uniq = [...new Set(silicons)];
  const quotes = uniq.filter((s) => chips[s]?.price.basis === "quote").length;
  return { quotes, list: uniq.length - quotes };
}
