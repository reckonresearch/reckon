import { chips } from "../lib/data";
import { longDate, perHour } from "../lib/format";
import { href } from "../lib/route";
import type { Workload } from "../lib/types";

/** The full product name, with berth's slug in small text beside it. */
export function ChipName({ silicon, label, link = true }: { silicon: string; label?: string; link?: boolean }) {
  const name = label ?? chips[silicon]?.name ?? silicon;
  return (
    <span className="chipname">
      {link ? <a href={href.chip(silicon)}>{name}</a> : name}
      <span className="chipname__slug">{silicon}</span>
    </span>
  );
}

/** Where an hourly price came from, in words: a dated quote or the list price. */
export function priceSourceText(silicon: string, short = false): string {
  const p = chips[silicon].price;
  if (p.basis === "quote")
    return short ? `${p.provider}, ${longDate(p.date)}` : `${p.provider} quote${p.tier ? `, ${p.tier}` : ""}, ${longDate(p.date)}`;
  return short ? "list price, not a quote" : `list price, not a quote, set ${longDate(p.date)}`;
}

/** An hourly price with its source and date, and availability when quoted. */
export function Price({ silicon, short }: { silicon: string; short?: boolean }) {
  const p = chips[silicon].price;
  return (
    <span className="price">
      <span className="num">{perHour(p.usd_per_hr)}</span>{" "}
      <a className="price__src" href={p.url} target="_blank" rel="noreferrer">
        {priceSourceText(silicon, short)}
      </a>
      {p.availability && <span className="price__avail">{p.availability}</span>}
      {p.note && <span className="price__note">{p.note.charAt(0).toUpperCase() + p.note.slice(1)}</span>}
    </span>
  );
}

/** Ranked chips whose silicon identity was asserted by the operator. */
export const reportedIdentity = (w: Workload) => w.ranked.filter((r) => r.identity === "self_reported");

/** Shown on a board while any ranked chip's identity was not read from the device. */
export function PreviewLabel({ w }: { w: Workload }) {
  const n = reportedIdentity(w).length;
  if (!n) return null;
  return (
    <p className="preview">
      <span className="preview__tag">Preview: results may change</span>
      <span className="preview__why">
        {n} of {w.ranked.length} ranked chips have their identity reported by the operator, not read from the device.
      </span>
    </p>
  );
}
