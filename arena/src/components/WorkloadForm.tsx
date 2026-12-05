import { workloads } from "../lib/data";
import { href } from "../lib/route";
import type { Workload } from "../lib/types";

// Layout pass: the form shows the selected preset's declaration. Editing and
// running a custom workload arrive in the build pass.

function Blank({ label, value, unit, wide }: { label: string; value: string | number; unit?: string; wide?: boolean }) {
  return (
    <label className={`blank${wide ? " blank--wide" : ""}`}>
      <span className="sr-only">{label}</span>
      <input defaultValue={value} key={`${label}-${value}`} aria-label={label} inputMode={typeof value === "number" ? "numeric" : undefined} />
      {unit && <span className="blank__unit">{unit}</span>}
    </label>
  );
}

function Field({ label, value, unit }: { label: string; value: string | number; unit?: string }) {
  return (
    <label className="field">
      <span className="field__label">{label}</span>
      <span className="field__box">
        <input defaultValue={value} key={`${label}-${value}`} inputMode={typeof value === "number" ? "numeric" : undefined} />
        {unit && <span className="field__unit">{unit}</span>}
      </span>
    </label>
  );
}

export function WorkloadForm({ current }: { current: Workload }) {
  const w = current.unsupported ? workloads[0] : current;
  const speed = w.tpot_ms ? Math.round(1000 / w.tpot_ms) : 0;
  return (
    <section className="form" aria-labelledby="form-title">
      <h1 id="form-title" className="form__title">
        Bring your workload. See what every chip delivers.
      </h1>

      {/* Desktop: a row of labeled fields. */}
      <form className="form__grid" onSubmit={(e) => e.preventDefault()}>
        <Field label="Model" value={w.model ?? ""} />
        <Field label="Prompt tokens" value={w.prompt_tokens} />
        <Field label="Output tokens" value={w.output_tokens} />
        <Field label="Batch per device, up to" value={w.max_batch} />
        <Field label="First token within" value={w.ttft_ms ?? ""} unit="ms" />
        <Field label="Each token within" value={w.tpot_ms ?? ""} unit="ms" />
        <div className="form__actions">
          <a className="button" href={href.result(w.id)}>
            See the result
          </a>
          <button type="button" className="link-button">
            or upload a trace
          </button>
        </div>
      </form>

      {/* Phone: the same declaration as one sentence with blanks. */}
      <form className="form__sentence" onSubmit={(e) => e.preventDefault()}>
        <p>
          Serve <Blank label="Model" value={w.model ?? ""} wide /> at up to <Blank label="Batch per device" value={w.max_batch} /> requests
          per device, first token within <Blank label="First token within" value={w.ttft_ms ?? ""} unit="ms" />, at{" "}
          <Blank label="Speed per request" value={speed} unit="tokens/s" /> each.
        </p>
        <p className="form__sentence-note">
          {w.prompt_tokens.toLocaleString("en-US")} prompt tokens and {w.output_tokens} output tokens per request.
        </p>
        <a className="button button--block" href={href.result(w.id)}>
          See the result
        </a>
      </form>

      <ul className="starters" aria-label="Preset workloads">
        {workloads.map((x) => (
          <li key={x.id}>
            <a href={href.home(x.id)} aria-current={x.id === current.id ? "true" : undefined}>
              <span className="starters__title">{x.title}</span>
              <span className="starters__blurb">{x.blurb}</span>
            </a>
          </li>
        ))}
      </ul>

      <ul className="diffs" aria-label="What is different here">
        <li>
          <strong>No hardware needed.</strong> Describe the workload; the answer comes from records.
        </li>
        <li>
          <strong>One answer per workload.</strong> One sentence and one number, before any chart.
        </li>
        <li>
          <strong>Ranked only when measured.</strong> A chip with no record shows as not yet measured.
        </li>
      </ul>
    </section>
  );
}
