import { ChipName, PreviewLabel, Price } from "../components/Bits";
import { Fig, Prov } from "../components/Prov";
import { Strip } from "../components/Strip";
import { useState } from "react";
import { Deadlines } from "../components/Deadlines";
import { Explainer } from "../components/Explainer";
import { Ignored, SnapNote } from "../components/Leaderboard";
import { availabilityText, deadlineText, finding, meta, priceMix, sentenceIsPreview, specFromParams, specQuery, useBoard } from "../lib/data";
import { capital, identityText, int, ms, times, tps, usd, usd4 } from "../lib/format";
import { href, type Params } from "../lib/route";
import { download, downloadPng, recordDocument, shareSvg } from "../lib/share";
import type { Row, Spec, Workload } from "../lib/types";

const slowerUrl = (r: Row) => r.records?.reduce((a, b) => (b.tpot_ms > a.tpot_ms ? b : a)).url;

function Answer({ r, role, w }: { r: Row; role: string; w: Workload }) {
  return (
    <article className="answer">
      <p className="answer__role">{role}</p>
      <h3 className="answer__chip">
        <ChipName silicon={r.silicon} label={r.label} />
      </h3>
      <p className="answer__fig num">
        <Fig href={slowerUrl(r)}>{usd(r.cost!)}</Fig>
        <Prov kind="measured" href={slowerUrl(r)} />
      </p>
      <p className="answer__unit">per million served tokens</p>
      <dl className="answer__facts">
        <div><dt>First token</dt><dd className="num">{ms(r.ttft_ms!)}</dd></div>
        <div><dt>Per token</dt><dd className="num">{ms(r.tpot_ms!)}</dd></div>
        <div><dt>Tokens/s</dt><dd className="num">{tps(r.tokens_per_s!)}</dd></div>
        <div><dt>Batch per device</dt><dd className="num">{r.batch}</dd></div>
        <div><dt>Premium</dt><dd className="num">{times(r.premium!)}</dd></div>
      </dl>
      <p className="answer__price">Price <Price silicon={r.silicon} /></p>
      <Strip ladder={r.ladder!} w={w} chosen={r.batch} label={r.label} />
      <p className="answer__note">{capital(identityText(r.identity))}.</p>
    </article>
  );
}

function Bars({ w }: { w: Workload }) {
  const max = Math.max(...w.ranked.map((r) => r.cost!));
  return (
    <ol className="bars">
      {w.ranked.map((r) => (
        <li key={r.label} className="bars__row">
          <div className="bars__head">
            <span className="bars__rank num">{r.rank}</span>
            <span className="bars__chip"><ChipName silicon={r.silicon} label={r.label} /></span>
            <span className="bars__track" aria-hidden="true">
              <span className="bars__fill" style={{ width: `${(r.cost! / max) * 100}%` }} />
              <span className="bars__range"
                style={{ left: `${(r.cost_low! / max) * 100}%`, width: `${Math.max(0.4, ((r.cost! - r.cost_low!) / max) * 100)}%` }} />
            </span>
            <span className="bars__val num">
              <Fig href={slowerUrl(r)} title={`Two records from one run: ${usd4(r.cost_low!)} and ${usd4(r.cost!)}`}>{usd(r.cost!)}</Fig>
            </span>
            <Prov kind="measured" href={slowerUrl(r)} />
          </div>
          <Strip ladder={r.ladder!} w={w} chosen={r.batch} label={r.label} />
        </li>
      ))}
    </ol>
  );
}

export function Result({ id, params }: { id: string; params: Params }) {
  const parsed = specFromParams(id, params);
  if (!parsed) return <p className="wrap empty">No workload called “{id}”. <a href={href.home()}>Back to the leaderboard</a>.</p>;
  return <ResultView spec={parsed.spec} ignored={parsed.ignored} pinned={params.d} />;
}

/** The permanent link: the spec, plus the data commit it was made from. */
export const shareUrl = (spec: Spec) => {
  const page = typeof location === "undefined" ? "" : `${location.origin}${location.pathname}`;
  return `${page}${href.result(spec.id, specQuery(spec, { d: meta.commit_short }))}`;
};

/** The text "Copy share link" puts on the clipboard: the link, and the preview label when the sentence needs it. */
export const shareText = (w: Workload, url: string) =>
  sentenceIsPreview(w) ? `Preview: results may change. ${url}` : url;

function ResultView({ spec, ignored, pinned }: { spec: Spec; ignored: string[]; pinned?: string }) {
  const w = useBoard(spec);
  const [copied, setCopied] = useState<string | null>(null);
  const lead = w.ranked[0];
  const second = w.ranked.find((r) => r.silicon === w.picks?.fastest && r !== lead) ?? w.ranked[1];
  const secondRole = second && second.silicon === w.picks?.fastest ? "Fastest that meets the deadline" : "Next cheapest";
  const url = shareUrl(spec);
  const mix = priceMix(w.ranked.map((r) => r.silicon));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareText(w, url));
      setCopied(sentenceIsPreview(w) ? "Link copied, with the label Preview: results may change." : "Link copied.");
    } catch {
      setCopied(shareText(w, url));
    }
  };
  const name = `chip-arena-${w.id}-${meta.commit_short}`;
  return (
    <main className="wrap result">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home(w.id, specQuery(w))}>Leaderboard</a> <span aria-hidden="true">/</span> <span>{w.title}</span>
      </nav>
      {pinned && pinned !== meta.commit_short && (
        <p className="pinned">
          This link was made from the records at <span className="mono">{pinned}</span>. The figures below are from the
          records at <span className="mono">{meta.commit_short}</span> and may differ.{" "}
          <a href={`${meta.repo_url}/tree/${encodeURIComponent(pinned)}/data/measured`}>Records at {pinned}</a>
        </p>
      )}
      <p className="eyebrow">Result · {w.title}</p>
      <h1 className="result__sentence">{finding(w)}</h1>
      <Deadlines w={w} to="result" />
      <SnapNote w={w} />
      <Ignored ignored={ignored} />
      <PreviewLabel w={w} />

      {lead && (
        <section className="hero" aria-label="The answer">
          <p className="hero__fig num">
            <Fig href={slowerUrl(lead)}>{usd(lead.cost!)}</Fig>
          </p>
          <div className="hero__side">
            <p className="hero__unit">per million served tokens on <ChipName silicon={lead.silicon} label={lead.label} /></p>
            <p className="hero__spread">
              <Prov kind="measured" href={slowerUrl(lead)} /> Two records from one run, at batch {lead.batch} per device:{" "}
              {usd4(lead.cost_low!)} and {usd4(lead.cost!)}. The figure uses the slower.{" "}
              {w.ranked.length === 1
                ? "It is the only chip ranked."
                : lead.rank_range![1] === lead.rank_range![0]
                  ? `Rank #${lead.rank_range![0]} of ${w.ranked.length} with either record.`
                  : `Rank #${lead.rank_range![0]} to #${lead.rank_range![1]} of ${w.ranked.length}, depending on the record.`}
            </p>
          </div>
        </section>
      )}

      {lead && (
        <section className={`answers${second ? "" : " answers--one"}`} aria-label={second ? "Two answers" : "The answer"}>
          <Answer r={lead} role={second ? "Cheapest that meets the deadline" : "The only chip that meets the deadline"} w={w} />
          {second && <Answer r={second} role={secondRole} w={w} />}
        </section>
      )}

      <section className="result__grid">
        <div className="result__main">
          <div className="section-head">
            <h2>Cost per served token, ranked</h2>
            <a href={href.method}>How we measure</a>
          </div>
          {lead && (
            <p className="legend">
              Under each chip, every measured record at batch 1 to {Math.max(...lead.ladder!.map((s) => s.batch), 1)}, placed by
              time to first token. <span className="legend__on">Filled</span> on time, <span className="legend__late">outlined</span>{" "}
              late. Tall marks are the batch the chip runs at.
            </p>
          )}
          {availabilityText(w) && <p className="avail-line">{availabilityText(w)}</p>}
          {w.ranked.length ? <Bars w={w} /> : <p className="empty">{finding(w)}</p>}
          {w.unranked.length > 0 && (
            <div className="out">
              <h3>Not ranked</h3>
              <ul>
                {w.unranked.map((r) => (
                  <li key={r.label}>
                    <ChipName silicon={r.silicon} label={r.label} />: {r.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {w.not_run.length > 0 && <Estimates w={w} />}
          <p className="stamp" aria-hidden="true">Reckon Research · Chip Arena</p>
        </div>

        <aside className="result__side">
          <section className="panel">
            <h2>Configuration</h2>
            <dl className="config">
              <div><dt>Model</dt><dd className="mono">{w.model}</dd></div>
              <div><dt>Prompt tokens</dt><dd className="num">{int(w.prompt_tokens)}</dd></div>
              <div><dt>Output tokens</dt><dd className="num">{int(w.output_tokens)}</dd></div>
              {w.at && (w.at.prompt !== w.prompt_tokens || w.at.output !== w.output_tokens) && (
                <div><dt>Read at</dt><dd>{int(w.at.prompt)} prompt and {int(w.at.output)} output tokens, the nearest measured setting</dd></div>
              )}
              <div><dt>Batch per device</dt><dd>1 to {w.max_batch} measured; each chip at its cheapest that meets the deadline</dd></div>
              <div><dt>Deadline</dt><dd>{deadlineText(w)}</dd></div>
              <div><dt>Quality floor</dt><dd>{meta.quality_floor} weights</dd></div>
              <div>
                <dt>Price</dt>
                <dd>
                  One device per hour, dated beside each chip:{" "}
                  {[mix.quotes ? `${mix.quotes} ${mix.quotes === 1 ? "quote" : "quotes"}` : "", mix.list ? `${mix.list} list ${mix.list === 1 ? "price" : "prices"}, not quotes` : ""].filter(Boolean).join(", ")}
                </dd>
              </div>
              <div><dt>Records</dt><dd>Two per setting, from one run per chip; the slower decides</dd></div>
              <div><dt>Source</dt><dd><a href={meta.tree_url}>data/measured at {meta.commit_short}</a></dd></div>
            </dl>
          </section>
          <section className="panel">
            <h2>Reproduce and share</h2>
            {lead && (
              <>
                <pre className="cmd"><code>{lead.command}</code></pre>
                <p className="panel__note">
                  Run from a checkout of reckon. Prints every record behind the {lead.label} figure and the arithmetic, line by line.
                </p>
              </>
            )}
            <div className="panel__actions">
              <button type="button" className="button button--quiet"
                onClick={() => download(`${name}.json`, JSON.stringify(recordDocument(w, url), null, 2) + "\n", "application/json")}>
                Download the record
              </button>
              <button type="button" className="button button--quiet" onClick={copy}>Copy share link</button>
              <button type="button" className="button button--quiet" onClick={() => downloadPng(shareSvg(w, url), `${name}.png`)}>
                Share image
              </button>
            </div>
            {copied && <p className="panel__note mono copied" role="status">{copied.startsWith("Link copied") ? copied : `Copy this: ${copied}`}</p>}
            <p className="panel__note">
              The link carries the workload, the deadlines and the data commit, <span className="mono">{meta.commit_short}</span>, so
              it opens this same result.
            </p>
          </section>
        </aside>
      </section>
      <Explainer />
    </main>
  );
}

/** berth's estimates for chips with no record, listed under the ranking and never in it. */
function Estimates({ w }: { w: Workload }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="out">
      <h3>Not yet measured</h3>
      <p className="out__note">
        {w.not_run.length} chips have no record for this workload.{" "}
        <button type="button" className="link-button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide berth's estimates" : "Show berth's estimates"}
        </button>
      </p>
      {open && (
        <ul>
          {w.estimates === null && <li>Loading berth's estimates for these lengths.</li>}
          {w.estimates?.length === 0 && <li>berth has no estimates at these lengths.</li>}
          {w.estimates?.map((r) => (
            <li key={r.silicon}>
              <ChipName silicon={r.silicon} label={r.label} />:{" "}
              {r.cost != null ? (
                <>
                  <span className="num">{usd(r.cost)}</span> <Prov kind="estimate" /> at batch {r.batch}
                  {r.devices && r.devices > 1 ? ` on ${r.devices} devices` : ""}. {r.reason ?? "berth predicts it meets the deadline."}{" "}
                  <code className="cmd-inline">{r.command}</code>
                </>
              ) : (
                r.reason
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
