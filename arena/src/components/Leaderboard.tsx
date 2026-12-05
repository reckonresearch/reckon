import { Fragment, useState } from "react";
import { chips, deadlineText, finding, meta, notRunText, workloads } from "../lib/data";
import { identityText, int, longDate, measuredOn, ms, msShort, times, tps, usd } from "../lib/format";
import { ChipName, PreviewLabel } from "./Bits";
import { href } from "../lib/route";
import type { Row, Workload } from "../lib/types";
import { Fig, Prov } from "./Prov";
import { Picks } from "./Picks";

const slower = (r: Row) =>
  r.records ? r.records.reduce((a, b) => (b.tpot_ms > a.tpot_ms ? b : a)).url : undefined;

function CostCell({ r, max }: { r: Row; max: number }) {
  const pct = r.cost ? Math.max(2, (r.cost / max) * 100) : 0;
  return (
    <td className="num cost-cell">
      <span className="cost-cell__bar" aria-hidden="true">
        <span className={`cost-cell__fill cost-cell__fill--${r.provenance}`} style={{ width: `${pct}%` }} />
      </span>
      <Fig href={slower(r)} title={r.records ? `Slower of ${r.records.length} records at batch ${r.batch}` : r.command}>
        {r.cost != null ? usd(r.cost) : "n/a"}
      </Fig>
    </td>
  );
}

function RowView({ r, max, open, onToggle }: { r: Row; max: number; open: boolean; onToggle: () => void }) {
  const measured = r.provenance === "measured";
  const date = measured ? `on or before ${longDate(meta.consolidated)}` : "not yet measured";
  return (
    <Fragment>
      <tr className={`lb-row${r.feasible ? "" : " lb-row--out"}${measured ? "" : " lb-row--est"}`}>
        <td className="num lb-rank">{r.rank ?? ""}</td>
        <td className="lb-chip">
          <ChipName silicon={r.silicon} label={r.label} />
          {measured && r.identity === "self_reported" && (
            <span className="id-mark" title={identityText(r.identity)}>
              ○<span className="sr-only"> {identityText(r.identity)}</span>
            </span>
          )}
          {r.batch != null && <span className="lb-sub">batch {r.batch} per device</span>}
        </td>
        <td className="lb-vendor col-wide">{r.vendor}</td>
        <CostCell r={r} max={max} />
        <td className="num col-wide">{r.premium != null ? times(r.premium) : ""}</td>
        <td className="num col-wide">{r.ttft_ms != null ? msShort(r.ttft_ms) : ""}</td>
        <td className="num col-wide">{r.tpot_ms != null ? msShort(r.tpot_ms) : ""}</td>
        <td className="num col-wide">{r.tokens_per_s != null ? tps(r.tokens_per_s) : ""}</td>
        <td className="lb-prov">
          <Prov kind={r.provenance} href={measured ? slower(r) : undefined} title={r.command} />
        </td>
        <td className="lb-date col-wide">{date}</td>
        <td className="col-narrow lb-more">
          <button type="button" aria-expanded={open} onClick={onToggle} aria-label={`More about ${r.label}`}>
            {open ? "−" : "+"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="lb-detail col-narrow-row">
          <td colSpan={11}>
            <dl>
              <div><dt>Vendor</dt><dd>{r.vendor}</dd></div>
              {r.premium != null && <div><dt>Premium</dt><dd className="num">{times(r.premium)}</dd></div>}
              {r.ttft_ms != null && <div><dt>First token</dt><dd className="num">{ms(r.ttft_ms)}</dd></div>}
              {r.tpot_ms != null && <div><dt>Per token</dt><dd className="num">{ms(r.tpot_ms)}</dd></div>}
              {r.tokens_per_s != null && <div><dt>Tokens/s</dt><dd className="num">{tps(r.tokens_per_s)}</dd></div>}
              <div><dt>Measured</dt><dd>{date}</dd></div>
            </dl>
            {r.reason && <p className="lb-reason">{r.reason}</p>}
          </td>
        </tr>
      )}
      {r.reason && !open && (
        <tr className="lb-reason-row">
          <td />
          <td colSpan={10} className="lb-reason">{r.reason}</td>
        </tr>
      )}
    </Fragment>
  );
}

function Table({ w }: { w: Workload }) {
  const [measuredOnly, setMeasuredOnly] = useState(true);
  const [open, setOpen] = useState<string | null>(null);
  const shown = [...w.ranked, ...w.unranked, ...(measuredOnly ? [] : w.estimates)];
  const max = Math.max(...shown.map((r) => r.cost ?? 0), 0.0001);
  const toggle = (k: string) => setOpen(open === k ? null : k);
  return (
    <div className="lb">
      <div className="lb__bar">
        <label className="switch">
          <input type="checkbox" checked={measuredOnly} onChange={(e) => setMeasuredOnly(e.target.checked)} />
          <span>Measured only</span>
        </label>
        <span className="lb__bar-right">
          <a href="#/method">How we measure</a>
          <a href={href.result(w.id)}>Open the result</a>
        </span>
      </div>
      <div className="lb__scroll">
        <table className="lb-table">
          <caption className="sr-only">{w.question}</caption>
          <thead>
            <tr>
              <th scope="col" className="num">#</th>
              <th scope="col">Chip</th>
              <th scope="col" className="col-wide">Vendor</th>
              <th scope="col" className="num">$ per M served tokens</th>
              <th scope="col" className="num col-wide">Premium</th>
              <th scope="col" className="num col-wide">First token, ms</th>
              <th scope="col" className="num col-wide">Per token, ms</th>
              <th scope="col" className="num col-wide">Tokens/s</th>
              <th scope="col">Source</th>
              <th scope="col" className="col-wide">Measured</th>
              <th scope="col" className="col-narrow"><span className="sr-only">More</span></th>
            </tr>
          </thead>
          <tbody>
            {w.ranked.map((r) => (
              <RowView key={r.label} r={r} max={max} open={open === r.label} onToggle={() => toggle(r.label)} />
            ))}
          </tbody>
          {w.unranked.length > 0 && (
            <tbody className="lb-group">
              <tr className="lb-divider">
                <th colSpan={11} scope="rowgroup">Not ranked: misses the deadline or the quality floor</th>
              </tr>
              {w.unranked.map((r) => (
                <RowView key={r.label} r={r} max={max} open={open === r.label} onToggle={() => toggle(r.label)} />
              ))}
            </tbody>
          )}
          {!measuredOnly && w.estimates.length > 0 && (
            <tbody className="lb-group">
              <tr className="lb-divider">
                <th colSpan={11} scope="rowgroup">
                  Estimates from berth, not ranked. Their first-token time is one request alone, with no wait behind
                  others, so it is not comparable to a measured one.
                </th>
              </tr>
              {w.estimates.map((r) => (
                <RowView key={r.label} r={r} max={max} open={open === `e-${r.label}`} onToggle={() => toggle(`e-${r.label}`)} />
              ))}
            </tbody>
          )}
        </table>
      </div>
      <p className="lb-legend">
        ○ Chip identity reported by the operator, not read from the device. Costs use each chip's hourly list price and the
        slower of two records. Every figure opens its record.
      </p>
      {measuredOnly && w.not_run.length > 0 && (
        <p className="lb-notrun">
          <span className="state state--none">Not yet measured</span> {notRunText(w)}.{" "}
          <button type="button" className="link-button" onClick={() => setMeasuredOnly(false)}>
            Show berth's estimates
          </button>
        </p>
      )}
      <p className="stamp" aria-hidden="true">Reckon Research · Chip Arena</p>
    </div>
  );
}

export function Leaderboard({ current }: { current: Workload }) {
  const w = current;
  const facts = [
    measuredOn(meta.consolidated),
    w.runs ? `${int(w.runs)} records` : null,
    `${new Set([...w.ranked, ...w.unranked].map((r) => r.silicon)).size} chips measured of ${Object.keys(chips).length}`,
  ].filter(Boolean);
  return (
    <section className="board" aria-labelledby="board-q">
      <div className="tabs" role="tablist" aria-label="Workloads">
        {workloads.map((x) => (
          <a key={x.id} role="tab" aria-selected={x.id === w.id} className="tab" href={href.home(x.id)}>
            {x.title}
          </a>
        ))}
        <a role="tab" aria-selected={false} className="tab" href="#/w/custom">
          Custom
        </a>
      </div>

      <p className="eyebrow">{w.title}</p>
      <h2 id="board-q" className="board__q">{w.question}</h2>
      <p className="facts">
        {facts.map((f) => (
          <span key={f}>{f}</span>
        ))}
      </p>
      <p className="declared">
        {w.model ? (
          <>
            <span className="mono">{w.model}</span>, {w.prompt_tokens.toLocaleString("en-US")} prompt tokens, {w.output_tokens} output
            tokens per request. {deadlineText(w)} Each chip runs at the batch size per device, measured from 1 to{" "}
            {w.max_batch}, that is cheapest while meeting both deadlines. Quality floor: {meta.quality_floor} weights.
          </>
        ) : (
          <>Embedding requests of {w.prompt_tokens} tokens. No output tokens, so no per-token deadline.</>
        )}
      </p>

      <PreviewLabel w={w} />
      <p className="finding">{finding(w)}</p>
      {w.picks && <Picks w={w} />}
      {!w.unsupported && <Table w={w} key={w.id} />}
      {w.unsupported && (
        <p className="lb-notrun">
          <span className="state state--none">Not run</span> {w.not_run.join(", ")}.
        </p>
      )}
    </section>
  );
}
