import { meta } from "../lib/data";
import { href } from "../lib/route";

export function Header() {
  return (
    <header className="top">
      <div className="wrap top__inner">
        <a className="brand" href={href.home()}>
          <span className="brand__org">Reckon Research</span>
          <span className="brand__sep" aria-hidden="true">/</span>
          <span className="brand__product">Chip Arena</span>
        </a>
        <nav className="top__nav" aria-label="Console">
          <a href={href.home()}>Leaderboard</a>
          <a href={href.run()}>Run</a>
          <a href={href.chips}>Chips</a>
          <a href={href.records()}>Records</a>
          <a href={href.method}>Method</a>
        </nav>
      </div>
    </header>
  );
}

export function Footer() {
  return (
    <footer className="foot">
      <div className="wrap foot__inner">
        <nav aria-label="Trust">
          <a href={href.method}>Method</a>
          <a href={href.changes}>Method change log</a>
          <a href={href.contributors}>Hardware contributors</a>
          <a href={href.customers}>Paying evaluation customers</a>
        </nav>
        <p className="foot__note">
          Every figure comes from <a href={meta.tree_url}>data/measured at {meta.commit_short}</a>, dated price quotes and
          berth's fleet table. Ranked by cost per served token only. No placement is paid for.
        </p>
      </div>
    </footer>
  );
}
