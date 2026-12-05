import { ms, usd } from "../lib/format";
import type { Row, Workload } from "../lib/types";
import { ChipName } from "./Bits";

/**
 * The picks, each computed from the data and none chosen by hand. When the
 * cheapest chip that meets the deadline is also the fastest, it is one pick.
 * The cheapest chip with no deadline only earns a hero figure if it meets the
 * deadline; otherwise it is a muted note, because it does not answer the
 * question the board asks.
 */
export function Picks({ w }: { w: Workload }) {
  const p = w.picks!;
  const cheapest = w.ranked[0];
  const fastest = w.ranked.find((r) => r.silicon === p.fastest)!;
  const same = fastest.silicon === cheapest.silicon;
  const overallRow = [...w.ranked, ...w.unranked].find((r) => r.silicon === p.overall && r.precision === "bf16");
  const overallMeets = overallRow?.ladder?.find((s) => s.batch === p.overall_batch)?.meets;
  const overallIsCheapest = p.overall === cheapest.silicon && p.overall_batch === cheapest.batch;
  return (
    <>
      <div className={`picks${same ? " picks--one" : ""}`}>
        <Pick
          label={same ? "Cheapest and fastest that meets the deadline" : "Cheapest that meets the deadline"}
          r={cheapest}
          fig={usd(cheapest.cost!)}
          text={
            same
              ? `Per million served tokens at batch ${cheapest.batch} per device, and ${ms(cheapest.tpot_ms!)} per output token, the shortest of the chips that meet the deadline.`
              : `Per million served tokens, at batch ${cheapest.batch} per device.`
          }
        />
        {!same && (
          <Pick
            label="Fastest that meets the deadline"
            r={fastest}
            fig={ms(fastest.tpot_ms!)}
            text={`Per output token. ${usd(fastest.cost!)} per million served tokens.`}
          />
        )}
      </div>
      {overallRow && !overallIsCheapest && (
        <p className={overallMeets ? "pick-note" : "pick-note pick-note--muted"}>
          Cheapest with no deadline: {overallRow.label}, {usd(p.overall_cost)} per million tokens at batch {p.overall_batch} per
          device. {overallMeets ? "It meets the deadline there too." : "It misses this deadline at that batch, so it is not a pick."}
        </p>
      )}
    </>
  );
}

function Pick({ label, r, fig, text }: { label: string; r: Row; fig: string; text: string }) {
  return (
    <div className="pick">
      <p className="pick__label">{label}</p>
      <p className="pick__chip">
        <ChipName silicon={r.silicon} label={r.label} />
      </p>
      <p className="pick__fig num">{fig}</p>
      <p className="pick__text">{text}</p>
    </div>
  );
}
