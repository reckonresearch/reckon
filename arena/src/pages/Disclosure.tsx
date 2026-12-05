import { href } from "../lib/route";

// The two disclosure lists. Each states its rule and its entries. There are no
// entries to show, and the page says so rather than leaving the list out.

const PAGES = {
  contributors: {
    title: "Hardware contributors",
    lede: "Organizations that supplied hardware for a measurement on this console.",
    rule: [
      "Any organization that lends, donates or discounts hardware used for a measurement here is listed on this page, with the chip it supplied, before any result from that hardware is published.",
      "Each chip page names who supplied its hardware.",
      "A contribution never changes a chip's rank, visibility or labels. Chips are ranked by cost per served token alone.",
    ],
  },
  customers: {
    title: "Paying evaluation customers",
    lede: "Organizations that pay Reckon Research to evaluate hardware.",
    rule: [
      "Any organization that pays Reckon Research for a hardware evaluation is listed on this page while the engagement runs.",
      "Private evaluation results never appear in this console.",
      "A payment never changes a chip's rank, visibility or labels. Chips are ranked by cost per served token alone.",
    ],
  },
} as const;

export function Disclosure({ kind }: { kind: keyof typeof PAGES }) {
  const p = PAGES[kind];
  return (
    <main className="wrap disclosure-page">
      <nav className="crumbs" aria-label="Breadcrumb">
        <a href={href.home()}>Leaderboard</a> <span aria-hidden="true">/</span> <span>{p.title}</span>
      </nav>
      <h1 className="disclosure-page__title">{p.title}</h1>
      <p className="disclosure-page__lede">{p.lede}</p>
      <section className="panel">
        <h2>Disclosure rule</h2>
        <ol className="disclosure-page__rule">
          {p.rule.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ol>
      </section>
      <section className="panel">
        <h2>Entries</h2>
        <p className="empty">No entries.</p>
      </section>
    </main>
  );
}
