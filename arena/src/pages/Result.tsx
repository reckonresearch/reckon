import { ChipName, PreviewLabel, Price } from "../components/Bits";
import { Fig, Prov } from "../components/Prov";
import { Strip } from "../components/Strip";
import { deadlineText, finding, meta, workloadById } from "../lib/data";
import { capital, identityText, ms, times, tps, usd, usd4 } from "../lib/format";
import { href } from "../lib/route";
import type { Row, Workload } from "../lib/types";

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

export function Result({ id }: { id: string }) {
  const w = workloadById(id);
  if (!w) return <p className="wrap empty">No workload called “{id}”.</p>;
  const lead = w.ranked[0];
  const second = w.ranked.find((r) => r.silicon === w.picks?.fastest && r !== lead) ?? w.ranked[1];
  const secondRole = second && second.silicon === w.picks?.fastest ? "Fastest that meets the deadline" : "Next cheapest";
  const fileUrl = lead?.records?.[0].url.replace(/#L\d+$/, "");
  return (
    <main className="wrap result">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home(w.id)}>Leaderboard</a> <span aria-hidden="true">/</span> <span>{w.title}</span>
      </nav>
      <p className="eyebrow">Result · {w.title}</p>
      <h1 className="result__sentence">{finding(w)}</h1>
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
              {lead.rank_range![1] === lead.rank_range![0]
                ? `Rank #${lead.rank_range![0]} of ${w.ranked.length} with either record.`
                : `Rank #${lead.rank_range![0]} to #${lead.rank_range![1]} of ${w.ranked.length}, depending on the record.`}
            </p>
          </div>
        </section>
      )}

      {lead && second && (
        <section className="answers" aria-label="Two answers">
          <Answer r={lead} role="Cheapest that meets the deadline" w={w} />
          <Answer r={second} role={secondRole} w={w} />
        </section>
      )}

      <section className="result__grid">
        <div className="result__main">
          <div className="section-head">
            <h2>Cost per served token, ranked</h2>
            <a href="#/method">How we measure</a>
          </div>
          <p className="legend">
            Under each chip, every measured record at batch 1 to {Math.max(...(lead?.ladder ?? []).map((s) => s.batch), 1)}, placed by time
            to first token. <span className="legend__on">Filled</span> on time, <span className="legend__late">outlined</span> late. Tall
            marks are the batch the chip runs at.
          </p>
          {w.ranked.length ? <Bars w={w} /> : <p className="empty">No measured chip meets this deadline.</p>}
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
          <p className="stamp" aria-hidden="true">Reckon Research · Chip Arena</p>
        </div>

        <aside className="result__side">
          <section className="panel">
            <h2>Configuration</h2>
            <dl className="config">
              <div><dt>Model</dt><dd className="mono">{w.model}</dd></div>
              <div><dt>Prompt tokens</dt><dd className="num">{w.prompt_tokens.toLocaleString("en-US")}</dd></div>
              <div><dt>Output tokens</dt><dd className="num">{w.output_tokens}</dd></div>
              <div><dt>Batch per device</dt><dd>1 to {w.max_batch} measured; each chip at its cheapest that meets the deadline</dd></div>
              <div><dt>Deadline</dt><dd>{deadlineText(w)}</dd></div>
              <div><dt>Quality floor</dt><dd>{meta.quality_floor} weights</dd></div>
              <div><dt>Price</dt><dd>Each chip's berth list price for one device, dated beside it</dd></div>
              <div><dt>Records</dt><dd>Two per setting, from one run per chip; the slower decides</dd></div>
              <div><dt>Source</dt><dd><a href={meta.tree_url}>data/measured at {meta.commit_short}</a></dd></div>
            </dl>
          </section>
          {lead && (
            <section className="panel">
              <h2>Reproduce</h2>
              <pre className="cmd"><code>{lead.command}</code></pre>
              <p className="panel__note">Prints every record behind the {lead.label} figure and the arithmetic, line by line.</p>
              <div className="panel__actions">
                <a className="button button--quiet" href={fileUrl}>Download the record</a>
                <button type="button" className="button button--quiet">Copy share link</button>
              </div>
            </section>
          )}
        </aside>
      </section>
    </main>
  );
}
