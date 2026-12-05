// Reads a workload trace in the browser. The file never leaves the page: it
// is parsed here to fill the form, and nothing from it is ranked or stored.
//
// Accepted: JSON Lines or CSV, one request (or one sounding record) per line,
// with a prompt length and an output length under any of these names.

const PROMPT_KEYS = ["prompt_tokens", "avg_prompt_tokens", "input_tokens", "usage.prompt_tokens", "usage.input_tokens"];
const OUTPUT_KEYS = ["output_tokens", "avg_output_tokens", "completion_tokens", "usage.completion_tokens", "usage.output_tokens"];
const MODEL_KEYS = ["model_name", "model"];

export interface TraceSummary {
  requests: number;
  skipped: number;
  prompt_median: number;
  output_median: number;
  max_batch: number | null;
  model: string | null;
}

const get = (o: Record<string, unknown>, path: string): unknown =>
  path.split(".").reduce<unknown>((v, k) => (v && typeof v === "object" ? (v as Record<string, unknown>)[k] : undefined), o);

const first = (o: Record<string, unknown>, keys: string[]) => {
  for (const k of keys) {
    const v = get(o, k);
    if (v !== undefined && v !== null && v !== "") return v;
  }
  return undefined;
};

export function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function splitCsv(line: string): string[] {
  const out: string[] = [];
  let cur = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') (cur += '"'), i++;
      else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") out.push(cur), (cur = "");
    else cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

function rows(text: string): Record<string, unknown>[] {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return [];
  if (lines[0].trim().startsWith("{")) {
    return lines.map((l) => {
      try {
        const v = JSON.parse(l);
        return v && typeof v === "object" ? v : {};
      } catch {
        return {};
      }
    });
  }
  if (lines[0].trim().startsWith("[")) {
    try {
      const v = JSON.parse(text);
      return Array.isArray(v) ? v : [];
    } catch {
      return [];
    }
  }
  const head = splitCsv(lines[0]);
  return lines.slice(1).map((l) => {
    const cells = splitCsv(l);
    return Object.fromEntries(head.map((h, i) => [h, cells[i]]));
  });
}

export function parseTrace(text: string, models: string[]): TraceSummary | { error: string } {
  const all = rows(text);
  if (!all.length) return { error: "The file is empty or is not JSON Lines, a JSON array or CSV." };
  const prompts: number[] = [], outputs: number[] = [], batches: number[] = [];
  const modelCount = new Map<string, number>();
  let skipped = 0;
  for (const r of all) {
    const p = Number(first(r, PROMPT_KEYS));
    const o = Number(first(r, OUTPUT_KEYS));
    if (!(p > 0 && o > 0)) {
      skipped++;
      continue;
    }
    prompts.push(p);
    outputs.push(o);
    const b = Number(r.batch);
    if (b > 0) batches.push(b);
    const m = first(r, MODEL_KEYS);
    if (typeof m === "string" && models.includes(m)) modelCount.set(m, (modelCount.get(m) ?? 0) + 1);
  }
  if (!prompts.length)
    return { error: `No line has both a prompt length and an output length. Expected one of ${PROMPT_KEYS.join(", ")} and one of ${OUTPUT_KEYS.join(", ")}.` };
  const model = [...modelCount.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  return {
    requests: prompts.length,
    skipped,
    prompt_median: Math.round(median(prompts)),
    output_median: Math.round(median(outputs)),
    max_batch: batches.length ? Math.max(...batches) : null,
    model,
  };
}

/** The form option nearest a value, by ratio. */
export function nearestOption(v: number, options: number[]): number {
  return options.reduce((a, b) => (Math.abs(Math.log(b / v)) < Math.abs(Math.log(a / v)) ? b : a));
}
