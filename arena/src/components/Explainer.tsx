import { useEffect, useState } from "react";
import { href } from "../lib/route";

const KEY = "chip-arena.explainer.v1";

/**
 * How a figure was measured, explained once. It sits over the page's bottom
 * edge rather than in the flow, so showing or dismissing it moves nothing.
 */
export function Explainer() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    try {
      setShow(localStorage.getItem(KEY) !== "seen");
    } catch {
      setShow(false);
    }
  }, []);
  if (!show) return null;
  const close = () => {
    try {
      localStorage.setItem(KEY, "seen");
    } catch {
      /* private mode: it shows again next time, which is harmless */
    }
    setShow(false);
  };
  return (
    <aside className="sheet" role="dialog" aria-labelledby="sheet-title">
      <div className="sheet__inner">
        <h2 id="sheet-title">How a figure is measured</h2>
        <ol>
          <li>Each chip served the model at batch sizes 1 to 32, two records per setting.</li>
          <li>At each batch, the slower record decides whether the chip meets both deadlines.</li>
          <li>The chip runs at the cheapest batch that meets them. Its cost is the hourly price over the tokens it delivers per hour.</li>
          <li>Chips without a record are never ranked. berth's estimates are shown only on request, and labeled.</li>
        </ol>
        <p>
          <a href={href.method}>The full method</a>
          <button type="button" className="button" onClick={close}>
            Got it
          </button>
        </p>
      </div>
    </aside>
  );
}
