import { chips, meta, presetBoard } from "../lib/data";
import { int, longDate, usd } from "../lib/format";
import { href } from "../lib/route";
import { Strip } from "../components/Strip";

/** Figure 1 is a drawing, not data, and says so. */
function Illustration() {
  const W = 560, H = 120;
  const ticks = [40, 120, 200, 280, 360, 440, 520];
  return (
    <figure className="method__fig">
      <p className="method__illus">Illustration</p>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="One request: a first token, then output tokens at a steady pace, against two deadlines">
        <line x1="20" x2={W - 20} y1="70" y2="70" className="frontier__grid" />
        <line x1="150" x2="150" y1="20" y2="100" className="frontier__deadline" />
        <text x="154" y="30" className="frontier__label">first-token deadline</text>
        <rect x="20" y="62" width="110" height="16" className="frontier__zone" />
        <text x="24" y="96" className="frontier__tick">waiting and prefill</text>
        {ticks.map((t, i) => (
          <rect key={t} x={130 + i * 52} y="62" width="10" height="16" className={i < 6 ? "strip__mark strip__mark--on" : "strip__mark"} />
        ))}
        <text x="300" y="50" className="frontier__label">each gap within the per-token deadline</text>
        <text x={W - 20} y="96" textAnchor="end" className="frontier__tick">time</text>
      </svg>
      <figcaption>Figure 1. A served token arrives inside both deadlines. Filled marks are served tokens; the outlined mark is late.</figcaption>
    </figure>
  );
}

export function Method() {
  const voice = presetBoard("voice-agent");
  const lead = voice.ranked[0];
  const quoted = Object.values(chips).filter((c) => c.price.basis === "quote");
  return (
    <main className="wrap method">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <span>Method</span>
      </nav>
      <p className="eyebrow">Method · <a href={href.changes}>change log</a></p>
      <h1 className="page-title">How the Chip Arena measures cost per served token</h1>
      <p className="page-lede">
        Every figure on this console is arithmetic on a measured record, an hourly price and a declared deadline. This page
        states each rule once. The same rules run in the page and in <code>tools/gen_arena_data.py</code>, and the tests check
        the two agree.
      </p>

      <section className="method__sec">
        <h2>1. What is ranked</h2>
        <p>
          Chips are ranked by one number: dollars per million served tokens for the stated workload. Nothing else changes the
          order. No placement is sold, no vendor reviews a result before it appears, and a contribution or a payment never
          changes a chip's rank, visibility or labels.
        </p>
      </section>

      <section className="method__sec">
        <h2>2. A served token</h2>
        <p>
          A served token is one output token delivered inside the workload's two deadlines, the time to the first token and the
          time between tokens, and at or above its quality floor. The floor here is {meta.quality_floor} weights; a run at a
          lower precision is shown but not ranked, because its quality was not measured.
        </p>
        <Illustration />
      </section>

      <section className="method__sec">
        <h2>3. The records</h2>
        <p>
          The corpus holds {int(meta.counts.records)} records from {meta.counts.runs} runs on {meta.counts.chips_measured} chips,
          consolidated on {longDate(meta.consolidated)}. Every figure comes from two records per setting, from one run per chip.
          A run serves one model at one precision, at batch sizes 1, 4, 8, 16 and 32 per device, three prompt lengths and two
          output lengths. A chip measured on two models, or at two precisions, has a run for each, and a board uses only the run
          for its model. A record holds the measured time to
          first token and time per output token. Where a chip's identity was read from the device, the record says so; where the
          operator reported it, the record says that, and the board carries a preview label.
        </p>
      </section>

      <section className="method__sec">
        <h2>4. Meeting a deadline</h2>
        <p>
          At each batch size a chip meets the deadline when the slower of its two records meets both bounds. With two records the
          slower stands in for the tail, which decides whether tokens arrive on time. A measured first-token time includes the wait
          behind the other requests in the batch.
        </p>
        {lead && (
          <figure className="method__fig">
            <Strip ladder={lead.ladder!} w={voice} chosen={lead.batch} label={lead.label} />
            <figcaption>
              Figure 2. Data. Every voice-agent record for the {lead.label}, placed by time to first token against the 300 ms
              deadline. Filled marks are on time on both bounds; tall marks are the batch it runs at.
            </figcaption>
          </figure>
        )}
      </section>

      <section className="method__sec">
        <h2>5. Cost</h2>
        <p>
          Cost per million served tokens is the hourly price for one device divided by the output tokens it delivers per hour at
          the chosen batch, from the slower record's time per output token:
        </p>
        <pre className="cmd"><code>price per hour / (batch / time per token × 3600) × 1,000,000</code></pre>
        <p>
          Each chip runs at the batch size, no larger than the workload allows, that is cheapest while meeting both deadlines.
          {lead && ` On the voice-agent board the ${lead.label} runs at batch ${lead.batch} for ${usd(lead.cost!)}.`} The faster
          record gives a second cost; the result page shows both, and the ranks either one allows.
        </p>
      </section>

      <section className="method__sec">
        <h2>6. Prices</h2>
        <p>
          A price is a dated quote where one exists: {quoted.length} chips are priced from quotes read on a provider's console,
          shown with the provider, the tier, the date and the availability at that moment. Every other chip uses berth's list
          price and is labeled "list price, not a quote". Prices change; the date beside each one says when it was true.
        </p>
      </section>

      <section className="method__sec">
        <h2>7. Custom workloads</h2>
        <p>
          A custom workload is read at the nearest measured setting for its model when its prompt and output lengths are each
          within a factor of {meta.snap_factor} of a measured one, and the page says which setting it used. Further away, nothing
          is ranked.
        </p>
      </section>

      <section className="method__sec">
        <h2>8. Estimates</h2>
        <p>
          A chip with no record is shown as not yet measured. On request the page shows berth's estimate for it, labeled
          estimate, with the command that produced it. Estimates are never ranked: berth's first-token time is one request's
          service time with no wait behind others, so it is a different quantity from a measured one.
        </p>
      </section>

      <section className="method__sec">
        <h2>9. What this console does not show</h2>
        <p>Results of private evaluations never appear here. Their number is published on the customers page.</p>
      </section>

      <section className="method__sec">
        <h2>10. Reproduce a figure</h2>
        <p>
          Every measured figure links to its record line at commit <span className="mono">{meta.commit_short}</span>. The result
          page gives a command that prints the records and the arithmetic for its leading chip, and a JSON download of every record
          behind the result. <a href={href.records()}>All records</a> can be filtered and downloaded.
        </p>
      </section>
    </main>
  );
}

const CHANGES: { date: string; text: string }[] = [
  {
    date: "2026-12-05",
    text: "Prices: five dated quotes for the measured chips (Runpod, on demand) replace berth's list prices for those chips. Every other chip stays at its list price, labeled as not a quote.",
  },
  {
    date: "2026-12-05",
    text: "Deadlines can be set on every board. Custom workloads are read at the nearest measured setting within a factor of 2, and the page says so; further away, nothing is ranked.",
  },
  {
    date: "2026-12-05",
    text: "First version. Rank by cost per million served tokens, from the slower of two records at the cheapest batch that meets both deadlines. Quality floor bf16. Estimates shown on request and never ranked.",
  },
  {
    date: "2026-11-08",
    text: "Corpus consolidated: 420 records from seven runs on five chips, in data/measured.",
  },
];

export function Changes() {
  return (
    <main className="wrap method">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <a href={href.method}>Method</a>{" "}
        <span aria-hidden="true">/</span> <span>Change log</span>
      </nav>
      <h1 className="page-title">Method change log</h1>
      <p className="page-lede">Every change to how a figure is computed, newest first. A change that moves a rank is listed here.</p>
      <ol className="changes">
        {CHANGES.map((c) => (
          <li key={c.text}>
            <time className="mono" dateTime={c.date}>{longDate(c.date)}</time>
            <p>{c.text}</p>
          </li>
        ))}
      </ol>
    </main>
  );
}
