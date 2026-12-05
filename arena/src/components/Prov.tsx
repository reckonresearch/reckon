import type { Provenance } from "../lib/types";

/**
 * The provenance tag that sits beside every figure. Measured is a solid box in
 * capitals; estimate is a dashed outline in lowercase italics, so the two read
 * apart in grayscale and without color.
 */
export function Prov({ kind, href, title }: { kind: Provenance; href?: string; title?: string }) {
  const label = kind === "measured" ? "MEASURED" : "estimate";
  const cls = `prov prov--${kind}`;
  return href ? (
    <a className={cls} href={href} title={title} target="_blank" rel="noreferrer">
      {label}
    </a>
  ) : (
    <span className={cls} title={title}>
      {label}
    </span>
  );
}

/** A figure that opens the record or command that produced it. */
export function Fig({ children, href, title }: { children: React.ReactNode; href?: string; title?: string }) {
  return href ? (
    <a className="fig" href={href} title={title} target="_blank" rel="noreferrer">
      {children}
    </a>
  ) : (
    <span className="fig">{children}</span>
  );
}
