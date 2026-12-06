// The share image and the record download. Both are built from a board alone,
// so what a visitor shares is exactly what the page showed.

import { finding, meta, sentenceIsPreview } from "./data";
import { int, usd } from "./format";
import type { Workload } from "./types";

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** Greedy word wrap by character count; the image uses a monospaced face. */
export function wrap(text: string, width: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    if (line && (line + " " + word).length > width) {
      lines.push(line);
      line = word;
    } else line = line ? `${line} ${word}` : word;
  }
  if (line) lines.push(line);
  return lines;
}

/** A 1200 by 630 image of a result: the sentence, the answer, the ranked bars. */
export function shareSvg(w: Workload, url: string): string {
  const W = 1200, H = 630, X = 64;
  const ink = "#0F1B33", muted = "#677189", accent = "#0C447C", bg = "#FAF9F6", rule = "#E2DFD7";
  const mono = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
  const sans = "Inter, system-ui, -apple-system, Segoe UI, sans-serif";
  const out: string[] = [];
  out.push(`<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`);
  out.push(`<rect width="${W}" height="${H}" fill="${bg}"/>`);
  out.push(`<text x="${X}" y="72" font-family="${mono}" font-size="18" letter-spacing="2" fill="${muted}">CHIP ARENA · ${esc(w.title.toUpperCase())}</text>`);
  if (sentenceIsPreview(w)) {
    // The label is about chip identity, so it travels with any image that names an operator-reported chip.
    out.push(`<rect x="${W - X - 330}" y="50" width="330" height="32" fill="none" stroke="${ink}" stroke-width="1.5"/>`);
    out.push(`<text x="${W - X - 165}" y="72" text-anchor="middle" font-family="${mono}" font-size="16" letter-spacing="1" fill="${ink}">PREVIEW: RESULTS MAY CHANGE</text>`);
  }
  const sentence = wrap(finding(w), 58).slice(0, 3);
  sentence.forEach((l, i) =>
    out.push(`<text x="${X}" y="${122 + i * 40}" font-family="${sans}" font-size="32" font-weight="600" fill="${ink}">${esc(l)}</text>`),
  );
  let y = 122 + sentence.length * 40 + 24;
  out.push(`<line x1="${X}" x2="${W - X}" y1="${y}" y2="${y}" stroke="${rule}" stroke-width="1"/>`);
  y += 44;
  const rows = w.ranked.slice(0, 5);
  if (rows.length) {
    const max = Math.max(...rows.map((r) => r.cost!));
    const barX = X + 360, barW = W - X - barX - 170;
    rows.forEach((r, i) => {
      const yy = y + i * 48;
      out.push(`<text x="${X}" y="${yy}" font-family="${mono}" font-size="20" fill="${muted}">${r.rank}</text>`);
      out.push(`<text x="${X + 36}" y="${yy}" font-family="${sans}" font-size="22" fill="${ink}">${esc(r.label)}</text>`);
      out.push(`<rect x="${barX}" y="${yy - 16}" width="${Math.max(4, (r.cost! / max) * barW)}" height="18" fill="${i === 0 ? accent : muted}" opacity="${i === 0 ? 1 : 0.45}"/>`);
      out.push(`<text x="${W - X}" y="${yy}" text-anchor="end" font-family="${mono}" font-size="22" fill="${ink}">${usd(r.cost!)} <tspan font-size="14" fill="${muted}">MEASURED</tspan></text>`);
    });
  } else {
    out.push(`<text x="${X}" y="${y}" font-family="${sans}" font-size="22" fill="${muted}">No measured chip is ranked for this workload.</text>`);
  }
  const spec = `${w.model}, ${int(w.prompt_tokens)} in, ${int(w.output_tokens)} out, first token ${w.ttft_ms} ms, ${w.tpot_ms} ms per token`;
  out.push(`<text x="${X}" y="${H - 84}" font-family="${mono}" font-size="16" fill="${muted}">$ per million served tokens · ${esc(spec)}</text>`);
  out.push(`<text x="${X}" y="${H - 54}" font-family="${mono}" font-size="16" fill="${muted}">Records at ${meta.commit_short} · ${esc(url.length > 96 ? url.slice(0, 93) + "..." : url)}</text>`);
  out.push(`<text x="${W - X}" y="${H - 54}" text-anchor="end" font-family="${sans}" font-size="18" font-weight="600" fill="${accent}">Reckon Research</text>`);
  out.push(`</svg>`);
  return out.join("");
}

/** Everything behind a result, as one JSON document a reader can check. */
export function recordDocument(w: Workload, url: string) {
  return {
    source: "Reckon Research Chip Arena",
    link: url,
    data_commit: meta.commit,
    records_tree: meta.tree_url,
    workload: {
      model: w.model,
      prompt_tokens: w.prompt_tokens,
      output_tokens: w.output_tokens,
      max_batch_per_device: w.max_batch,
      first_token_deadline_ms: w.ttft_ms,
      per_token_deadline_ms: w.tpot_ms,
      read_at_measured_setting: w.at,
    },
    definitions: {
      cost: "hourly price for one device / output tokens per hour at the chosen batch, from the slower record's time per output token, per million",
      served_token: "an output token delivered inside both deadlines",
      quality_floor: meta.quality_floor,
    },
    ranked: w.ranked.map((r) => ({
      rank: r.rank,
      silicon: r.silicon,
      chip: r.label,
      cost_per_million_served_tokens: r.cost,
      cost_faster_record: r.cost_low,
      rank_range: r.rank_range,
      batch_per_device: r.batch,
      price_per_hour: r.price_hr,
      first_token_ms: r.ttft_ms,
      ms_per_token: r.tpot_ms,
      command: r.command,
      records: r.records,
    })),
    not_ranked: w.unranked.map((r) => ({ silicon: r.silicon, chip: r.label, reason: r.reason, records: r.records })),
    not_yet_measured: w.not_run,
  };
}

export function download(name: string, body: BlobPart, type: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([body], { type }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** Draws the SVG onto a canvas and saves it as a PNG. */
export async function downloadPng(svg: string, name: string) {
  const img = new Image();
  const src = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  await new Promise<void>((ok, fail) => {
    img.onload = () => ok();
    img.onerror = () => fail(new Error("share image failed to render"));
    img.src = src;
  });
  const canvas = document.createElement("canvas");
  canvas.width = 1200;
  canvas.height = 630;
  canvas.getContext("2d")!.drawImage(img, 0, 0);
  URL.revokeObjectURL(src);
  const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/png"));
  if (blob) download(name, blob, "image/png");
}
