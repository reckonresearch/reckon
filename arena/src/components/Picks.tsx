import { ms, usd } from "../lib/format";
import { href } from "../lib/route";
import type { Workload } from "../lib/types";

/** Three picks, each computed from the data. None is chosen by hand. */
export function Picks({ w }: { w: Workload }) {
  const p = w.picks!;
  const cheapest = w.ranked[0];
  const fastest = w.ranked.find((r) => r.silicon === p.fastest)!;
  const overallRow = [...w.ranked, ...w.unranked].find((r) => r.silicon === p.overall && r.precision === "bf16");
  const overallMeets = overallRow?.ladder?.find((s) => s.batch === p.overall_batch)?.meets;
  return (
    <div className="picks">
      <div className="pick">
        <p className="pick__label">Cheapest that meets the deadline</p>
        <p className="pick__chip"><a href={href.chip(cheapest.silicon)}>{cheapest.label}</a></p>
        <p className="pick__fig num">{usd(cheapest.cost!)}</p>
        <p className="pick__text">Per million served tokens, at batch {cheapest.batch}.</p>
      </div>
      <div className="pick">
        <p className="pick__label">Fastest</p>
        <p className="pick__chip"><a href={href.chip(fastest.silicon)}>{fastest.label}</a></p>
        <p className="pick__fig num">{ms(fastest.tpot_ms!)}</p>
        <p className="pick__text">
          Per output token, the shortest of the chips that meet the deadline.
          {fastest.silicon === cheapest.silicon ? " Also the cheapest." : ` ${usd(fastest.cost!)} per million served tokens.`}
        </p>
      </div>
      <div className="pick">
        <p className="pick__label">Cheapest overall</p>
        <p className="pick__chip"><a href={href.chip(p.overall)}>{p.overall}</a></p>
        <p className="pick__fig num">{usd(p.overall_cost)}</p>
        <p className="pick__text">
          Per million tokens at batch {p.overall_batch} with no deadline.{" "}
          {overallMeets ? "It meets the deadline there too." : "Too slow for this deadline at that batch."}
        </p>
      </div>
    </div>
  );
}
