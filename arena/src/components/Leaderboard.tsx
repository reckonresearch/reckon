import { Fragment, useState } from "react";
import { availabilityText, chips, deadlineText, finding, loadGrid, meta, notRunText, presets, priceMix, specQuery } from "../lib/data";
import { atPresetDeadlines, isExact } from "../lib/engine";
import { identityText, int, measuredOn, ms, msShort, times, tps, usd } from "../lib/format";
import { Deadlines } from "./Deadlines";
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
          {r.batch != null && (
            <span className="lb-sub">
              batch {r.batch} per device{r.devices && r.devices > 1 ? `, ${r.devices} devices` : ""}
            </span>
          )}
        </td>
        <td className="lb-vendor col-wide">{r.vendor}</td>
        <CostCell r={r} max={max} />
        <td className="num col-wide">{r.premium != null ? times(r.premium) : ""}</td>
        <td className="num col-wide">{r.ttft_ms != null ? msShort(r.ttft_ms) : ""}</td>
        <td className="num col-wide">{r.tpot_ms != null ? msShort(r.tpot_ms) : ""}</td>
        <td className="num col-wide">{r.tokens_per_s != null ? tps(r.tokens_per_s) : ""}</td>
        <td className="lb-prov">
          {measured ? (
            <Prov kind="measured" href={slower(r)} title={r.command} />
          ) : (
            <button type="button" className="prov prov--estimate prov--button" aria-expanded={open} onClick={onToggle}
              title="Show the berth command">
              estimate
            </button>
          )}
        </td>
        <td className="col-narrow lb-more">
          <button type="button" aria-expanded={open} onClick={onToggle} aria-label={`More about ${r.label}`}>
            {open ? "−" : "+"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="lb-detail col-narrow-row">
          <td colSpan={10}>
            <dl>
              <div><dt>Vendor</dt><dd>{r.vendor}</dd></div>
              {r.premium != null && <div><dt>Premium</dt><dd className="num">{times(r.premium)}</dd></div>}
              {r.ttft_ms != null && <div><dt>First token</dt><dd className="num">{ms(r.ttft_ms)}</dd></div>}
              {r.tpot_ms != null && <div><dt>Per token</dt><dd className="num">{ms(r.tpot_ms)}</dd></div>}
              {r.tokens_per_s != null && <div><dt>Tokens/s</dt><dd className="num">{tps(r.tokens_per_s)}</dd></div>}
            </dl>
            {r.reason && <p className="lb-reason">{r.reason}</p>}
            {r.command && (
              <p className="lb-cmd">
                {measured ? "Reproduce" : "berth command"}: <code>{r.command}</code>
              </p>
            )}
          </td>
        </tr>
      )}
      {r.reason && !open && (
        <tr className="lb-reason-row">
          <td />
          <td colSpan={9} className="lb-reason">{r.reason}</td>
        </tr>
      )}
    </Fragment>
  );
}

function Table({ w }: { w: Workload }) {
  const [measuredOnly, setMeasuredOnly] = useState(true);
  const [open, setOpen] = useState<string | null>(null);
  const estimates = w.estimates ?? [];
  const shown = [...w.ranked, ...w.unranked, ...(measuredOnly ? [] : estimates)];
  const max = Math.max(...shown.map((r) => r.cost ?? 0), 0.0001);
  const toggle = (k: string) => setOpen(open === k ? null : k);
  const mix = priceMix([...w.ranked, ...w.unranked].map((r) => r.silicon));
  const showEstimates = () => {
    loadGrid().catch(() => undefined);
    setMeasuredOnly(false);
  };
  const avail = availabilityText(w);
  return (
    <div className="lb">
      {avail && <p className="avail-line">{avail}</p>}
      <div className="lb__bar">
        <label className="switch">
          <input type="checkbox" checked={measuredOnly} onChange={(e) => (e.target.checked ? setMeasuredOnly(true) : showEstimates())} />
          <span>Measured only</span>
        </label>
        <span className="lb__bar-right">
          <a href={href.method}>How we measure</a>
          <a href={href.result(w.id, specQuery(w))}>Open the result</a>
        </span>
      </div>
      {(w.ranked.length > 0 || w.unranked.length > 0 || !measuredOnly) && (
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
                  <th colSpan={10} scope="rowgroup">Not ranked: misses the deadline or the quality floor</th>
                </tr>
                {w.unranked.map((r) => (
                  <RowView key={r.label} r={r} max={max} open={open === r.label} onToggle={() => toggle(r.label)} />
                ))}
              </tbody>
            )}
            {!measuredOnly && (
              <tbody className="lb-group">
                <tr className="lb-divider">
                  <th colSpan={10} scope="rowgroup">
                    {w.estimates === null
                      ? "Loading berth's estimates for these lengths."
                      : estimates.length
                        ? "Estimates from berth, not ranked. Their first-token time is one request alone, with no wait behind others, so it is not comparable to a measured one."
                        : "berth has no estimates at these lengths. The form offers the lengths it was run at."}
                  </th>
                </tr>
                {estimates.map((r) => (
                  <RowView key={r.label} r={r} max={max} open={open === `e-${r.label}`} onToggle={() => toggle(`e-${r.label}`)} />
                ))}
              </tbody>
            )}
          </table>
        </div>
      )}
      <p className="lb-legend">
        ○ Chip identity reported by the operator, not read from the device. Costs use the slower of two records and each
        chip's hourly price for one device:{" "}
        {mix.quotes > 0 && `${mix.quotes} dated ${mix.quotes === 1 ? "quote" : "quotes"}`}
        {mix.quotes > 0 && mix.list > 0 && ", "}
        {mix.list > 0 && `${mix.list} at berth's list price, not a quote`}. Every figure opens its record.
      </p>
      {measuredOnly && w.not_run.length > 0 && (
        <p className="lb-notrun">
          <span className="state state--none">Not yet measured</span> {notRunText(w)}.{" "}
          <button type="button" className="link-button" onClick={showEstimates}>
            Show berth's estimates
          </button>
        </p>
      )}
      <p className="stamp" aria-hidden="true">Reckon Research · Chip Arena</p>
    </div>
  );
}

/** The measured setting a custom spec was read at, said plainly. */
export function SnapNote({ w }: { w: Workload }) {
  if (!w.at || isExact(w, w.at)) return null;
  return (
    <p className="snap-note">
      Read at the nearest measured setting: {int(w.at.prompt)} prompt tokens and {int(w.at.output)} output tokens, against
      your {int(w.prompt_tokens)} and {int(w.output_tokens)}. Nothing was measured at your exact lengths.
    </p>
  );
}

export function Ignored({ ignored }: { ignored: string[] }) {
  if (!ignored.length) return null;
  return (
    <p className="snap-note">
      Ignored {ignored.length === 1 ? "a value" : "values"} in the link that did not parse: <span className="mono">{ignored.join(", ")}</span>.
    </p>
  );
}

export function Leaderboard({ current, ignored = [] }: { current: Workload; ignored?: string[] }) {
  const w = current;
  const measuredChips = new Set([...w.ranked, ...w.unranked].map((r) => r.silicon)).size;
  const facts = [
    measuredOn(meta.consolidated),
    w.at ? `${int(w.runs)} records` : null,
    `${measuredChips} chips measured of ${Object.keys(chips).length}`,
  ].filter(Boolean) as string[];
  return (
    <section className="board" aria-labelledby="board-q">
      <div className="tabs" role="tablist" aria-label="Workloads">
        {presets.map((x) => (
          <a key={x.id} role="tab" aria-selected={x.id === w.id} className="tab" href={href.home(x.id)}>
            {x.title}
          </a>
        ))}
        <a role="tab" aria-selected={w.id === "custom"} className="tab" href={href.home("custom", w.id === "custom" ? specQuery(w) : "")}>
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
      <Deadlines w={w} />
      <p className="declared">
        <span className="mono">{w.model}</span>, {int(w.prompt_tokens)} prompt tokens, {int(w.output_tokens)} output tokens per
        request. {deadlineText(w)} Each chip runs at the batch size per device, measured from 1 to {w.max_batch}, that is
        cheapest while meeting both deadlines. Quality floor: {meta.quality_floor} weights.
        {w.preset && !atPresetDeadlines(w) && " These are not the preset's deadlines."}
      </p>
      <SnapNote w={w} />
      <Ignored ignored={ignored} />

      <PreviewLabel w={w} />
      <p className="finding">{finding(w)}</p>
      {w.picks && <Picks w={w} />}
      <Table w={w} key={w.id} />
    </section>
  );
}
