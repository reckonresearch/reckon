// The frozen data, bundled with the page so the first paint carries every
// number and nothing shifts when it loads.
import raw from "../data/arena.json";
import type { ArenaData, Row, Workload } from "./types";
import { list, ratio, usd } from "./format";

export const data = raw as unknown as ArenaData;
export const { meta, workloads, chips } = data;

export const workloadById = (id: string): Workload | undefined => workloads.find((w) => w.id === id);
export const rankable = workloads.filter((w) => !w.unsupported);

export function rowFor(w: Workload, silicon: string): Row | undefined {
  return w.ranked.find((r) => r.silicon === silicon);
}

/** The one sentence that opens a leaderboard or a result. Built from the data. */
export function finding(w: Workload): string {
  if (w.unsupported) return w.unsupported;
  if (!w.ranked.length) {
    const any = w.unranked.length > 0;
    return any
      ? "No measured chip meets this deadline."
      : "No chip has been measured at this context length yet. The estimates below are not ranked.";
  }
  const p = w.picks!;
  const cheapest = w.ranked[0];
  const fastest = w.ranked.find((r) => r.silicon === p.fastest)!;
  if (w.ranked.length === 1) {
    return `${cheapest.label} is the only measured chip that meets this deadline, at ${usd(cheapest.cost!)} per million served tokens.`;
  }
  if (cheapest.silicon === fastest.silicon) {
    const next = w.ranked[1];
    return `${cheapest.label} is both the cheapest and the fastest chip that meets this deadline. It costs ${ratio(next.cost! / cheapest.cost!)} less than ${next.label}, the next cheapest.`;
  }
  return `The cheapest chip that meets this deadline, ${cheapest.label}, costs ${ratio(fastest.cost! / cheapest.cost!)} less than the fastest, ${fastest.label}.`;
}

/** "First token within 300 ms, 50 ms per output token." */
export function deadlineText(w: Workload): string {
  if (w.ttft_ms == null || w.tpot_ms == null) return "No deadline applies.";
  return `First token within ${w.ttft_ms} ms, then ${w.tpot_ms} ms per output token.`;
}

export function notRunText(w: Workload): string {
  return list(w.not_run.map((s) => chips[s]?.name ?? s));
}
