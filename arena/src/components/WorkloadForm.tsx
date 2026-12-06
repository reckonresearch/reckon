import { useEffect, useRef, useState } from "react";
import { canonical, meta, presets, specQuery } from "../lib/data";
import { int } from "../lib/format";
import { go, href } from "../lib/route";
import { nearestOption, parseTrace } from "../lib/trace";
import type { Spec } from "../lib/types";

const withValue = (opts: number[], v: number) => [...new Set([...opts, v])].sort((a, b) => a - b);
const BATCH_OPTIONS = meta.batches;

function Select({ label, value, options, onChange, fmt = (v) => int(v), cls = "field" }: {
  label: string;
  value: number | string;
  options: (number | string)[];
  onChange: (v: string) => void;
  fmt?: (v: number) => string;
  cls?: string;
}) {
  const box = (
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      {options.map((o) => (
        <option key={o} value={o}>
          {typeof o === "number" ? fmt(o) : o}
        </option>
      ))}
    </select>
  );
  if (cls === "blank") return <span className="blank blank--select">{box}</span>;
  return (
    <label className="field">
      <span className="field__label">{label}</span>
      <span className="field__box">{box}</span>
    </label>
  );
}

function Num({ label, value, unit, onChange, blank }: { label: string; value: number; unit: string; onChange: (v: number) => void; blank?: boolean }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const input = (
    <input
      value={text}
      inputMode="decimal"
      aria-label={label}
      onChange={(e) => {
        setText(e.target.value);
        const v = Number(e.target.value);
        if (v > 0 && isFinite(v)) onChange(v);
      }}
    />
  );
  if (blank)
    return (
      <span className="blank">
        {input}
        <span className="blank__unit">{unit}</span>
      </span>
    );
  return (
    <label className="field">
      <span className="field__label">{label}</span>
      <span className="field__box">
        {input}
        <span className="field__unit">{unit}</span>
      </span>
    </label>
  );
}

/**
 * The workload form. Desktop shows labeled fields; a phone shows the same
 * declaration as one sentence with blanks. Lengths are chosen from the values
 * berth has been run at, so an estimate is never interpolated; a measured
 * figure is read at the nearest measured setting, and the result says so.
 */
export function WorkloadForm({ current, full = false }: { current: Spec; full?: boolean }) {
  const [draft, setDraft] = useState<Spec>(current);
  const [traceNote, setTraceNote] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => setDraft(current), [current.id, current.model, current.prompt_tokens, current.output_tokens, current.max_batch, current.ttft_ms, current.tpot_ms]);
  const set = (patch: Partial<Spec>) => setDraft((d) => ({ ...d, ...patch }));
  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    const s = canonical(draft);
    go(href.result(s.id, specQuery(s)));
  };
  const onFile = async (f: File | undefined) => {
    if (!f) return;
    if (f.size > 50 * 1024 * 1024) {
      setTraceNote("That file is over 50 MB. Send a sample of its lines instead.");
      return;
    }
    const res = parseTrace(await f.text(), meta.form.models);
    if ("error" in res) {
      setTraceNote(res.error);
      return;
    }
    const prompt = nearestOption(res.prompt_median, meta.form.prompts);
    const output = nearestOption(res.output_median, meta.form.outputs);
    const batch = res.max_batch ? BATCH_OPTIONS.filter((b) => b <= res.max_batch!).pop() ?? 1 : draft.max_batch;
    set({ prompt_tokens: prompt, output_tokens: output, max_batch: batch, ...(res.model ? { model: res.model } : {}) });
    const parts = [
      `Read ${int(res.requests)} requests${res.skipped ? ` (${int(res.skipped)} lines without both lengths skipped)` : ""}.`,
      `Median prompt ${int(res.prompt_median)} tokens${prompt !== res.prompt_median ? `, set to ${int(prompt)}, the nearest length the form offers` : ""}.`,
      `Median output ${int(res.output_median)} tokens${output !== res.output_median ? `, set to ${int(output)}` : ""}.`,
      res.model ? `Model ${res.model}.` : "No model in the file matched one berth knows; the model is unchanged.",
      "The file stayed in this browser.",
    ];
    setTraceNote(parts.join(" "));
  };
  const speed = +(1000 / draft.tpot_ms).toFixed(1);
  const prompts = withValue(meta.form.prompts, draft.prompt_tokens);
  const outputs = withValue(meta.form.outputs, draft.output_tokens);
  const batches = withValue(BATCH_OPTIONS, draft.max_batch);
  return (
    <section className={`form${full ? " form--full" : ""}`} aria-labelledby="form-title">
      <h1 id="form-title" className="form__title">
        {full ? "Run a workload" : "Bring your workload. See what every chip delivers."}
      </h1>
      {full && (
        <p className="page-lede">
          Describe the workload, or upload a trace of it. The answer comes at once from measured records. Where no record is
          close, berth's estimates are shown, labeled, and never ranked.
        </p>
      )}

      <form className="form__grid" onSubmit={submit}>
        <Select label="Model" value={draft.model} options={meta.form.models} onChange={(v) => set({ model: v })} />
        <Select label="Prompt tokens" value={draft.prompt_tokens} options={prompts} onChange={(v) => set({ prompt_tokens: +v })} />
        <Select label="Output tokens" value={draft.output_tokens} options={outputs} onChange={(v) => set({ output_tokens: +v })} />
        <Select label="Batch per device, up to" value={draft.max_batch} options={batches} onChange={(v) => set({ max_batch: +v })} />
        <Num label="First token within" value={draft.ttft_ms} unit="ms" onChange={(v) => set({ ttft_ms: v })} />
        <Num label="Each token within" value={draft.tpot_ms} unit="ms" onChange={(v) => set({ tpot_ms: v })} />
        <div className="form__actions">
          <button className="button" type="submit">See the result</button>
          <button type="button" className="link-button" onClick={() => fileRef.current?.click()}>
            or upload a trace
          </button>
        </div>
      </form>

      <form className="form__sentence" onSubmit={submit}>
        <p>
          Serve <Select cls="blank" label="Model" value={draft.model} options={meta.form.models} onChange={(v) => set({ model: v })} /> at up to{" "}
          <Select cls="blank" label="Batch per device" value={draft.max_batch} options={batches} onChange={(v) => set({ max_batch: +v })} /> requests
          per device, first token within <Num blank label="First token within" value={draft.ttft_ms} unit="ms" onChange={(v) => set({ ttft_ms: v })} />,
          at <Num blank label="Speed per request" value={speed} unit="tokens/s" onChange={(v) => set({ tpot_ms: +(1000 / v).toFixed(2) })} /> each.
        </p>
        <p className="form__sentence-note">
          <Select cls="blank" label="Prompt tokens" value={draft.prompt_tokens} options={prompts} onChange={(v) => set({ prompt_tokens: +v })} /> prompt
          tokens and{" "}
          <Select cls="blank" label="Output tokens" value={draft.output_tokens} options={outputs} onChange={(v) => set({ output_tokens: +v })} /> output
          tokens per request.
        </p>
        <button className="button button--block" type="submit">See the result</button>
        <button type="button" className="link-button" onClick={() => fileRef.current?.click()}>
          or upload a trace
        </button>
      </form>

      <input ref={fileRef} type="file" accept=".jsonl,.json,.csv,.txt" hidden onChange={(e) => onFile(e.target.files?.[0])} />
      {traceNote && <p className="trace-note" role="status">{traceNote}</p>}
      {full && (
        <p className="form__help">
          A trace is JSON Lines, a JSON array or CSV, one request per line, with a prompt length (<code>prompt_tokens</code>,{" "}
          <code>input_tokens</code> or <code>avg_prompt_tokens</code>) and an output length (<code>output_tokens</code>,{" "}
          <code>completion_tokens</code> or <code>avg_output_tokens</code>). A sounding trace works as it is. The form takes the
          median of each.
        </p>
      )}

      {!full && (
        <>
          <ul className="starters" aria-label="Preset workloads">
            {presets.map((x) => (
              <li key={x.id}>
                <a href={href.home(x.id)} aria-current={x.id === current.id ? "true" : undefined}>
                  <span className="starters__title">{x.title}</span>
                  <span className="starters__blurb">{x.blurb}</span>
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** What is different here, said once, under the board. */
export function Diffs() {
  return (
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
  );
}
