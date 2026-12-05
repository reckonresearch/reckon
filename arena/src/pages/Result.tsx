import { Fig, Prov } from "../components/Prov";
import { Strip } from "../components/Strip";
import { deadlineText, finding, meta, workloadById } from "../lib/data";
import { capital, identityText, ms, perHour, times, tps, usd, usd4 } from "../lib/format";
import { href } from "../lib/route";
import type { Row, Workload } from "../lib/types";

const slowerUrl = (r: Row) => r.records?.reduce((a, b) => (b.tpot_ms > a.tpot_ms ? b : a)).url;

function Answer({ r, role, w }: { r: Row; role: string; w: Workload }) {
  return (
    <article className="answer">
      <p className="answer__role">{role}</p>
      <h3 className="answer__chip">
        <a href={href.chip(r.silicon)}>{r.label}</a> <span className="answer__vendor">{r.vendor}</span>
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
        <div><dt>Batch</dt><dd className="num">{r.batch}</dd></div>
        <div><dt>Premium</dt><dd className="num">{times(r.premium!)}</dd></div>
        <div><dt>Price</dt><dd className="num">{perHour(r.price_hr)}</dd></div>
      </dl>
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
            <a className="bars__chip" href={href.chip(r.silicon)}>{r.label}</a>
            <span className="bars__track" aria-hidden="true">
              <span className="bars__fill" style={{ width: `${(r.cost! / max) * 100}%` }} />
              <span className="bars__range"
                style={{ left: `${(r.cost_low! / max) * 100}%`, width: `${Math.max(0.4, ((r.cost! - r.cost_low!) / max) * 100)}%` }} />
            </span>
            <span className="bars__val num">
              <Fig href={slowerUrl(r)} title={`${r.records!.length} records: ${usd4(r.cost_low!)} and ${usd4(r.cost!)}`}>{usd(r.cost!)}</Fig>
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

      {lead && (
        <section className="hero" aria-label="The answer">
          <p className="hero__fig num">
            <Fig href={slowerUrl(lead)}>{usd(lead.cost!)}</Fig>
          </p>
          <div className="hero__side">
            <p className="hero__unit">per million served tokens on <a href={href.chip(lead.silicon)}>{lead.label}</a></p>
            <p className="hero__spread">
              <Prov kind="measured" href={slowerUrl(lead)} /> Two records at batch {lead.batch}: {usd4(lead.cost_low!)} and{" "}
              {usd4(lead.cost!)}. Rank #{lead.rank_range![0]}
              {lead.rank_range![1] !== lead.rank_range![0] ? ` to #${lead.rank_range![1]}` : ""} of {w.ranked.length} across that spread.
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
                    <a href={href.chip(r.silicon)}>{r.label}</a>: {r.reason}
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
              <div><dt>Users at once</dt><dd className="num">up to {w.users}</dd></div>
              <div><dt>Deadline</dt><dd>{deadlineText(w)}</dd></div>
              <div><dt>Quality floor</dt><dd>{meta.quality_floor} weights</dd></div>
              <div><dt>Price</dt><dd>{meta.price_basis}</dd></div>
              <div><dt>Batch</dt><dd>The cheapest that meets both deadlines on the slower of two records</dd></div>
              <div><dt>Records</dt><dd><a href={meta.tree_url}>data/measured at {meta.commit_short}</a></dd></div>
            </dl>
          </section>
          {lead && (
            <section className="panel">
              <h2>Reproduce</h2>
              <pre className="cmd"><code>{lead.command}</code></pre>
              <p className="panel__note">Prints every record behind {lead.label}'s figure and the arithmetic, line by line.</p>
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
