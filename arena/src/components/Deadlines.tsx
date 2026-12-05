import { specQuery } from "../lib/data";
import { go, href } from "../lib/route";
import type { Spec, Workload } from "../lib/types";

export const TTFT_OPTIONS = [100, 200, 300, 500, 1000, 2000, 4000, 8000];
export const TPOT_OPTIONS = [10, 15, 20, 25, 30, 40, 50, 75, 100, 200];

const withValue = (opts: number[], v: number) => [...new Set([...opts, v])].sort((a, b) => a - b);

/**
 * The two deadlines, set on the board itself. A change re-ranks every chip
 * from its records at once and is written into the link, so the board a
 * visitor sees is the board they share.
 */
export function Deadlines({ w, to = "home" }: { w: Workload; to?: "home" | "result" }) {
  const set = (patch: Partial<Spec>) => {
    const next = { ...w, ...patch };
    const q = specQuery(next);
    go(to === "home" ? href.home(next.id, q) : href.result(next.id, q), true);
  };
  const changed = w.preset && (w.preset.ttft_ms !== w.ttft_ms || w.preset.tpot_ms !== w.tpot_ms);
  return (
    <div className="deadlines" role="group" aria-label="Deadlines">
      <label className="deadline">
        <span className="deadline__label">First token within</span>
        <select value={w.ttft_ms} onChange={(e) => set({ ttft_ms: +e.target.value })}>
          {withValue(TTFT_OPTIONS, w.ttft_ms).map((v) => (
            <option key={v} value={v}>
              {v >= 1000 ? `${v / 1000} s` : `${v} ms`}
            </option>
          ))}
        </select>
      </label>
      <label className="deadline">
        <span className="deadline__label">Each output token within</span>
        <select value={w.tpot_ms} onChange={(e) => set({ tpot_ms: +e.target.value })}>
          {withValue(TPOT_OPTIONS, w.tpot_ms).map((v) => (
            <option key={v} value={v}>
              {v} ms ({+(1000 / v).toFixed(1)} tokens/s)
            </option>
          ))}
        </select>
      </label>
      {changed && w.preset && (
        <span className="deadlines__note">
          Preset: {w.preset.ttft_ms} ms and {w.preset.tpot_ms} ms.{" "}
          <button type="button" className="link-button" onClick={() => set({ ttft_ms: w.preset!.ttft_ms, tpot_ms: w.preset!.tpot_ms })}>
            Reset
          </button>
        </span>
      )}
    </div>
  );
}
