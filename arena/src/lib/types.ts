// The shape of src/data/arena.json, written by tools/gen_arena_data.py, and
// of the boards the page computes from it.

export type Provenance = "measured" | "estimate";

/** line, batch, prompt tokens, output tokens, first token ms, ms per token */
export type RawRecord = [number, number, number, number, number, number];

export interface Cell {
  cell: string;
  silicon: string;
  model: string;
  precision: string;
  precision_note: string | null;
  identity: "captured" | "self_reported";
  file: string;
  url: string;
  records: RawRecord[];
}

/** One estimate step: batch, devices, first token ms, ms per token, tokens/s, cost. */
export type EstimateStep = [number, number, number, number, number, number] | null;
/** "model|prompt|output" -> silicon -> one step per batch size. */
export type EstimateTable = Record<string, Record<string, EstimateStep[]>>;

export interface PriceSource {
  usd_per_hr: number;
  basis: "quote" | "list";
  url: string;
  date: string;
  provider?: string;
  tier?: string | null;
  availability?: string | null;
  listed_as?: string | null;
}

export interface ChipRun {
  cell: string;
  model: string;
  precision: string;
  precision_note: string | null;
  identity: "captured" | "self_reported";
  records: number;
  url: string;
  batches: number[];
  prompt_tokens: number[];
  output_tokens: number[];
}

export interface Chip {
  silicon: string;
  name: string;
  vendor: string;
  kind: string;
  memory_gb: number;
  price: PriceSource;
  measured: boolean;
  runs: ChipRun[];
}

export interface Preset {
  id: string;
  title: string;
  question: string;
  blurb: string;
  model: string;
  prompt_tokens: number;
  output_tokens: number;
  max_batch: number;
  ttft_ms: number;
  tpot_ms: number;
}

export interface Meta {
  commit: string;
  commit_short: string;
  repo_url: string;
  tree_url: string;
  consolidated: string;
  built: string;
  quality_floor: string;
  batches: number[];
  snap_factor: number;
  form: { models: string[]; prompts: number[]; outputs: number[] };
  price_basis: string;
  supplier: string;
  counts: { records: number; chips_measured: number; chips_known: number; models_measured: number; runs: number };
}

export interface ArenaData {
  meta: Meta;
  presets: Preset[];
  cells: Cell[];
  chips: Record<string, Chip>;
  estimates: EstimateTable;
}

/** What a visitor asks: a model, two lengths, a batch limit and two deadlines. */
export interface Spec {
  /** A preset id, or "custom". */
  id: string;
  model: string;
  prompt_tokens: number;
  output_tokens: number;
  max_batch: number;
  ttft_ms: number;
  tpot_ms: number;
}

export interface RecordRef {
  line: number;
  url: string;
  prompt_tokens: number;
  output_tokens: number;
  batch: number;
  ttft_ms: number;
  tpot_ms: number;
  on_time: boolean;
}

export interface LadderStep {
  batch: number;
  meets: boolean;
  cost: number;
  records: RecordRef[];
}

export interface Row {
  silicon: string;
  label: string;
  vendor: string;
  provenance: Provenance;
  price_hr: number;
  devices?: number;
  feasible: boolean;
  why?: "deadline" | "quality" | "no-fit" | null;
  reason: string | null;
  batch?: number;
  cost?: number;
  cost_low?: number;
  ttft_ms?: number;
  tpot_ms?: number;
  tokens_per_s?: number;
  command?: string;
  // Measured rows only.
  cell?: string;
  precision?: string;
  identity?: "captured" | "self_reported";
  records?: RecordRef[];
  ladder?: LadderStep[];
  unconstrained?: { batch: number; cost: number };
  rank?: number;
  premium?: number;
  rank_range?: [number, number];
}

export interface Picks {
  cheapest: string;
  fastest: string;
  overall: string;
  overall_cost: number;
  overall_batch: number;
}

/** The measured setting a board is read at. */
export interface At {
  prompt: number;
  output: number;
}

/** One workload's board: the spec plus every row, computed on the page. */
export interface Workload extends Spec {
  title: string;
  question: string;
  blurb: string;
  /** The preset this spec came from, if any, with its declared deadlines. */
  preset: Preset | null;
  at: At | null;
  ranked: Row[];
  unranked: Row[];
  /** null while berth's estimates for a custom spec are still loading. */
  estimates: Row[] | null;
  not_run: string[];
  picks: Picks | null;
  runs: number;
}
