import { Prov } from "../components/Prov";
import { cells, chips, meta } from "../lib/data";
import { int, msShort } from "../lib/format";
import { go, href, query, type Params } from "../lib/route";
import { download } from "../lib/share";

export interface FlatRecord {
  silicon: string;
  chip: string;
  model: string;
  precision: string;
  identity: string;
  cell: string;
  line: number;
  url: string;
  batch: number;
  prompt_tokens: number;
  output_tokens: number;
  ttft_ms: number;
  tpot_ms: number;
}

export const allRecords: FlatRecord[] = cells.flatMap((c) =>
  c.records.map((r) => ({
    silicon: c.silicon,
    chip: chips[c.silicon]?.name ?? c.silicon,
    model: c.model,
    precision: c.precision,
    identity: c.identity,
    cell: c.cell,
    line: r[0],
    url: `${c.url}#L${r[0]}`,
    batch: r[1],
    prompt_tokens: r[2],
    output_tokens: r[3],
    ttft_ms: r[4],
    tpot_ms: r[5],
  })),
);

const FILTERS: { key: string; label: string; get: (r: FlatRecord) => string }[] = [
  { key: "chip", label: "Chip", get: (r) => r.silicon },
  { key: "model", label: "Model", get: (r) => r.model },
  { key: "precision", label: "Precision", get: (r) => r.precision },
  { key: "batch", label: "Batch", get: (r) => String(r.batch) },
  { key: "output", label: "Output tokens", get: (r) => String(r.output_tokens) },
];

export function filterRecords(params: Params): FlatRecord[] {
  return allRecords.filter((r) => FILTERS.every((f) => !params[f.key] || f.get(r) === params[f.key]));
}

export function toCsv(rows: FlatRecord[]): string {
  const cols: (keyof FlatRecord)[] = ["silicon", "model", "precision", "identity", "cell", "line", "batch", "prompt_tokens", "output_tokens", "ttft_ms", "tpot_ms", "url"];
  return [cols.join(","), ...rows.map((r) => cols.map((c) => String(r[c])).join(","))].join("\n") + "\n";
}

export function Records({ params }: { params: Params }) {
  const rows = filterRecords(params);
  const set = (k: string, v: string) => go(href.records(query({ ...params, [k]: v || undefined })), true);
  const options = (f: (typeof FILTERS)[number]) => {
    // Counts reflect the other filters, so each option says how many records it leaves.
    const others = allRecords.filter((r) => FILTERS.every((g) => g === f || !params[g.key] || g.get(r) === params[g.key]));
    const counts = new Map<string, number>();
    for (const r of others) counts.set(f.get(r), (counts.get(f.get(r)) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => (isNaN(+a[0]) ? a[0].localeCompare(b[0]) : +a[0] - +b[0]));
  };
  const stamp = `chip-arena-records-${meta.commit_short}`;
  return (
    <main className="wrap records">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <span>Records</span>
      </nav>
      <h1 className="page-title">Every measured record</h1>
      <p className="page-lede">
        {int(meta.counts.records)} records from {meta.counts.runs} runs on {meta.counts.chips_measured} chips, copied unchanged from{" "}
        <a href={meta.tree_url}>data/measured at {meta.commit_short}</a>. Each line number opens the record on GitHub.
      </p>
      <div className="filters" role="group" aria-label="Filter records">
        {FILTERS.map((f) => (
          <label key={f.key} className="filter">
            <span className="filter__label">{f.label}</span>
            <select value={params[f.key] ?? ""} onChange={(e) => set(f.key, e.target.value)}>
              <option value="">All</option>
              {options(f).map(([v, n]) => (
                <option key={v} value={v}>
                  {v} ({n})
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <div className="records__bar">
        <span className="num">{int(rows.length)} of {int(allRecords.length)} records</span>
        <span className="records__actions">
          <button type="button" className="button button--quiet" onClick={() => download(`${stamp}.json`, JSON.stringify(rows, null, 2) + "\n", "application/json")}>
            Download JSON
          </button>
          <button type="button" className="button button--quiet" onClick={() => download(`${stamp}.csv`, toCsv(rows), "text/csv")}>
            Download CSV
          </button>
          {Object.keys(params).length > 0 && (
            <a href={href.records()} className="records__clear">Clear filters</a>
          )}
        </span>
      </div>
      <div className="lb__scroll">
        <table className="raw">
          <thead>
            <tr>
              <th scope="col">Chip</th>
              <th scope="col">Model</th>
              <th scope="col" className="col-wide">Precision</th>
              <th scope="col" className="col-wide">Identity</th>
              <th scope="col" className="num">Batch</th>
              <th scope="col" className="num col-wide">Prompt</th>
              <th scope="col" className="num col-wide">Output</th>
              <th scope="col" className="num">First token, ms</th>
              <th scope="col" className="num">Per token, ms</th>
              <th scope="col">Record</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.cell}-${r.line}`}>
                <td><a href={href.chip(r.silicon)}>{r.chip}</a></td>
                <td className="mono">{r.model}</td>
                <td className="col-wide">{r.precision}</td>
                <td className="col-wide">{r.identity === "captured" ? "read" : "reported"}</td>
                <td className="num">{r.batch}</td>
                <td className="num col-wide">{int(r.prompt_tokens)}</td>
                <td className="num col-wide">{r.output_tokens}</td>
                <td className="num">{msShort(r.ttft_ms)}</td>
                <td className="num">{r.tpot_ms.toFixed(2)}</td>
                <td className="raw__src">
                  <Prov kind="measured" href={r.url} title={`${r.cell}, line ${r.line}`} /> <span className="mono">L{r.line}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p className="empty">No record matches these filters.</p>}
      <p className="lb-legend">Identity: read from the device, or reported by the operator. Times are as recorded, not rounded for ranking.</p>
    </main>
  );
}
