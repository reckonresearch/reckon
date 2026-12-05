import { useState } from "react";
import { Price } from "../components/Bits";
import { chips, presetBoard, presets } from "../lib/data";
import { usd } from "../lib/format";
import { href } from "../lib/route";

/** One card per chip in berth's fleet, with its rank on each preset board. */
export function Chips() {
  const [q, setQ] = useState("");
  const [vendor, setVendor] = useState("");
  const boards = presets.map((p) => presetBoard(p.id));
  const all = Object.values(chips);
  const vendors = [...new Set(all.map((c) => c.vendor))].sort();
  const match = (c: (typeof all)[number]) =>
    (!vendor || c.vendor === vendor) && (!q || `${c.name} ${c.silicon} ${c.vendor}`.toLowerCase().includes(q.toLowerCase()));
  // Measured chips first, then by name. Never by anything paid for.
  const shown = all.filter(match).sort((a, b) => Number(b.measured) - Number(a.measured) || a.name.localeCompare(b.name));
  return (
    <main className="wrap chips-page">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <span>Chips</span>
      </nav>
      <h1 className="page-title">Chips</h1>
      <p className="page-lede">
        Every chip berth knows. {all.filter((c) => c.measured).length} have measured records; the rest show as not yet measured
        and are never ranked.
      </p>
      <div className="filters" role="group" aria-label="Find a chip">
        <label className="filter filter--grow">
          <span className="filter__label">Search</span>
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or slug" />
        </label>
        <div className="vendor-filter" role="group" aria-label="Vendor">
          <button type="button" aria-pressed={!vendor} onClick={() => setVendor("")}>
            All <span className="num">{all.length}</span>
          </button>
          {vendors.map((v) => (
            <button key={v} type="button" aria-pressed={vendor === v} onClick={() => setVendor(vendor === v ? "" : v)}>
              {v} <span className="num">{all.filter((c) => c.vendor === v).length}</span>
            </button>
          ))}
        </div>
      </div>
      <ul className="cards">
        {shown.map((c) => (
          <li key={c.silicon} className="card">
            <h2 className="card__name">
              <a href={href.chip(c.silicon)}>{c.name}</a>
            </h2>
            <p className="card__meta">
              <span className="mono">{c.silicon}</span> · {c.vendor} {c.kind} · <span className="num">{c.memory_gb} GB</span>
            </p>
            <p className="card__price"><Price silicon={c.silicon} short /></p>
            <ul className="card__ranks">
              {boards.map((b) => {
                const r = b.ranked.find((x) => x.silicon === c.silicon);
                const out = b.unranked.find((x) => x.silicon === c.silicon && x.why === "deadline");
                return (
                  <li key={b.id}>
                    <a href={href.home(b.id)}>{b.title}</a>{" "}
                    {r ? (
                      <span className="rank-chip num">#{r.rank} of {b.ranked.length} · {usd(r.cost!)}</span>
                    ) : out ? (
                      <span className="state state--late">cannot meet this deadline</span>
                    ) : (
                      <span className="state state--none">not yet measured</span>
                    )}
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ul>
      {!shown.length && <p className="empty">No chip matches.</p>}
    </main>
  );
}
