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

/** An hourly price with the date it was set and the line it was set on. */
export function Price({ silicon, short }: { silicon: string; short?: boolean }) {
  const c = chips[silicon];
  return (
    <span className="price">
      <span className="num">{perHour(c.price_hr)}</span>{" "}
      <a className="price__src" href={c.price_url} target="_blank" rel="noreferrer">
        {short ? `list, ${longDate(c.price_set)}` : `berth list price, set ${longDate(c.price_set)}`}
      </a>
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
