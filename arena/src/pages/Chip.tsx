import { Frontier } from "../components/Frontier";
import { Price } from "../components/Bits";
import { Fig, Prov } from "../components/Prov";
import { chips, meta, presetBoard, presets } from "../lib/data";
import { identityText, int, list, longDate, usd, usd4 } from "../lib/format";
import { href } from "../lib/route";
import type { Row, Workload } from "../lib/types";

const article = (vendor: string) => (/^(a|e|i|o|u|nvidia)/i.test(vendor) ? "an" : "a");
const slowerUrl = (r: Row) => r.records?.reduce((a, b) => (b.tpot_ms > a.tpot_ms ? b : a)).url;

interface Standing {
  w: Workload;
  row?: Row;
  where: "ranked" | "unranked" | "estimate" | "none";
}

function standing(w: Workload, silicon: string): Standing {
  const ranked = w.ranked.find((r) => r.silicon === silicon);
  if (ranked) return { w, row: ranked, where: "ranked" };
  const out = w.unranked.find((r) => r.silicon === silicon && r.precision === meta.quality_floor);
  if (out) return { w, row: out, where: "unranked" };
  const est = w.estimates?.find((r) => r.silicon === silicon);
  if (est) return { w, row: est, where: "estimate" };
  return { w, where: "none" };
}

function DotRow({ s, silicon }: { s: Standing; silicon: string }) {
  const { w, row } = s;
  const all = w.ranked.map((r) => r.cost!);
  const costs = [...all, ...(s.where === "unranked" && row?.cost != null ? [row.cost] : [])];
  const lo = Math.min(...costs);
  const hi = Math.max(...costs);
  // Ends sit 3 percent in from each side, so the end dots are not clipped.
  const pos = (c: number) => `${3 + (hi > lo ? (c - lo) / (hi - lo) : 0.5) * 94}%`;
  return (
    <li className="dots__row">
      <div className="dots__name">
        <a href={href.home(w.id)}>{w.title}</a>
        <span className="dots__sub">{w.ranked.length ? `${w.ranked.length} measured chips meet the deadline` : "No measured chip ranked"}</span>
      </div>
      <div className="dots__scale">
      <div className="dots__track" aria-hidden="true">
        {w.ranked.map((r) => (
          <span key={r.label} className={`dots__dot${r.silicon === silicon ? " dots__dot--me" : ""}`} style={{ left: pos(r.cost!) }} />
        ))}
        {s.where === "unranked" && row?.cost != null && (
          <span className="dots__dot dots__dot--me dots__dot--late" style={{ left: pos(row.cost) }} />
        )}
      </div>
      {costs.length > 0 && (
        <div className="dots__ends num">
          <span>{usd(lo)}</span>
          <span>{usd(hi)} per million served tokens</span>
        </div>
      )}
      </div>
      <div className="dots__rank">
        {s.where === "ranked" && (
          <>
            <Fig href={slowerUrl(row!)}><span className="num dots__big">#{row!.rank}</span></Fig> <span className="dots__of">of {w.ranked.length}</span>
          </>
        )}
        {s.where === "unranked" && <span className="state state--late">Cannot meet this deadline</span>}
        {s.where === "estimate" && <span className="state state--none">Not yet measured</span>}
        {s.where === "none" && <span className="state state--none">Not run</span>}
      </div>
    </li>
  );
}

export function ChipPage({ silicon }: { silicon: string }) {
  const chip = chips[silicon];
  if (!chip) return <p className="wrap empty">No chip called “{silicon}”.</p>;
  const stand = presets.map((p) => standing(presetBoard(p.id), silicon));
  const ranked = stand.filter((s) => s.where === "ranked").sort((a, b) => a.row!.rank! - b.row!.rank! || a.row!.cost! - b.row!.cost!);
  const best = ranked[0];
  const records = chip.runs.reduce((n, r) => n + r.records, 0);
  const ids = [...new Set(chip.runs.map((r) => r.identity))];

  let sentence = `The ${chip.name} is ${article(chip.kind)} ${chip.kind} from ${chip.vendor}.`;
  if (!chip.measured) sentence += " It has not been measured yet, so it is not ranked for any workload.";
  else if (best && best.row!.rank === 1)
    sentence += ` It is the cheapest of ${best.w.ranked.length} chips for ${best.w.title.toLowerCase()} at ${usd(best.row!.cost!)} per million served tokens.`;
  else if (best)
    sentence += ` Its best result is #${best.row!.rank} of ${best.w.ranked.length} for ${best.w.title.toLowerCase()}, at ${usd(best.row!.cost!)} per million served tokens.`;
  else sentence += " It does not meet the deadline of any preset workload.";

  return (
    <main className="wrap chip">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <a href={href.chips}>Chips</a>
      </nav>
      <p className="eyebrow">{chip.vendor} · {chip.kind}</p>
      <h1 className="chip__name">{chip.name}</h1>
      <p className="chip__slug mono">{silicon}</p>
      <p className="chip__sentence">{sentence}</p>

      <dl className="strip-facts">
        <div><dt>Maker</dt><dd>{chip.vendor}</dd></div>
        <div><dt>Memory</dt><dd className="num">{chip.memory_gb} GB</dd></div>
        <div><dt>Hourly price</dt><dd><Price silicon={silicon} short /></dd></div>
        <div><dt>Records</dt><dd className="num">{chip.measured ? int(records) : "none"}</dd></div>
        <div><dt>Last measured</dt><dd>{chip.measured ? `On or before ${longDate(meta.consolidated)}` : "Not yet measured"}</dd></div>
        <div><dt>Hardware from</dt><dd>{chip.measured ? "Rented by Reckon Research" : "n/a"}</dd></div>
      </dl>
      <p className="disclosure">
        {chip.measured ? (
          <>
            Hardware disclosure: {meta.supplier} Silicon {list(ids.map(identityText))}.
          </>
        ) : (
          <>Hardware disclosure: no hardware for this chip has been rented or contributed.</>
        )}
      </p>

      {best && (
        <section className="hero hero--chip" aria-label="Best result">
          <p className="hero__fig num"><Fig href={slowerUrl(best.row!)}>{usd(best.row!.cost!)}</Fig></p>
          <div className="hero__side">
            <p className="hero__unit">per million served tokens, {best.w.title.toLowerCase()}, batch {best.row!.batch} per device</p>
            <p className="hero__spread">
              <Prov kind="measured" href={slowerUrl(best.row!)} /> Two records from one run: {usd4(best.row!.cost_low!)} and{" "}
              {usd4(best.row!.cost!)}. The figure uses the slower.{" "}
              {best.row!.rank_range![1] === best.row!.rank_range![0]
                ? `Rank #${best.row!.rank_range![0]} of ${best.w.ranked.length} with either record.`
                : `Rank #${best.row!.rank_range![0]} to #${best.row!.rank_range![1]} of ${best.w.ranked.length}, depending on the record.`}
            </p>
          </div>
        </section>
      )}

      <section className="chip__section">
        <div className="section-head">
          <h2>Every workload</h2>
          <span className="section-head__note">Rank on the board, by cost per served token</span>
        </div>
        <ul className="dots">
          {stand.map((s) => (
            <DotRow key={s.w.id} s={s} silicon={silicon} />
          ))}
        </ul>
      </section>

      {best && (
        <section className="chip__section">
          <div className="section-head">
            <h2>Cost against speed, {best.w.title.toLowerCase()}</h2>
            <a href="#/method">How we measure</a>
          </div>
          <Frontier w={best.w} silicon={silicon} />
        </section>
      )}

      <section className="chip__section">
        <div className="section-head">
          <h2>Records and conditions</h2>
        </div>
        {chip.runs.length ? (
          <div className="lb__scroll">
            <table className="runs">
              <thead>
                <tr>
                  <th scope="col">Run</th>
                  <th scope="col">Model</th>
                  <th scope="col">Precision</th>
                  <th scope="col">Identity</th>
                  <th scope="col" className="num">Records</th>
                  <th scope="col">Batch sizes</th>
                  <th scope="col">Prompt tokens</th>
                  <th scope="col">Output tokens</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {chip.runs.map((r) => (
                  <tr key={r.cell}>
                    <td className="mono"><a href={href.records(`?chip=${silicon}&model=${r.model}`)}>{r.cell}</a></td>
                    <td className="mono">{r.model}</td>
                    <td>{r.precision}{r.precision_note ? ", assumed (recorded before precision was logged)" : ""}</td>
                    <td>{r.identity === "captured" ? "read from the device" : "reported by the operator"}</td>
                    <td className="num">{r.records}</td>
                    <td className="num">{r.batches.join(", ")}</td>
                    <td className="num">{r.prompt_tokens.map((p) => p.toLocaleString("en-US")).join(", ")}</td>
                    <td className="num">{r.output_tokens.join(", ")}</td>
                    <td><Prov kind="measured" href={r.url} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty"><span className="state state--none">Not yet measured</span> No record exists for the {chip.name}.</p>
        )}
      </section>
    </main>
  );
}
