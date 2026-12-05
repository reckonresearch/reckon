// The shape of src/data/arena.json, written by tools/gen_arena_data.py.

export type Provenance = "measured" | "estimate";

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

export interface Workload {
  id: string;
  title: string;
  question: string;
  blurb: string;
  model: string | null;
  prompt_tokens: number;
  output_tokens: number;
  max_batch: number;
  ttft_ms: number | null;
  tpot_ms: number | null;
  unsupported?: string;
  ranked: Row[];
  unranked: Row[];
  estimates: Row[];
  not_run: string[];
  picks?: Picks | null;
  runs?: number;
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
  price_set: string;
  price_url: string;
  vendor: string;
  kind: string;
  memory_gb: number;
  price_hr: number;
  measured: boolean;
  runs: ChipRun[];
}

export interface Meta {
  commit: string;
  commit_short: string;
  repo_url: string;
  tree_url: string;
  consolidated: string;
  built: string;
  quality_floor: string;
  price_basis: string;
  supplier: string;
  counts: {
    records: number;
    chips_measured: number;
    chips_known: number;
    models_measured: number;
    runs: number;
  };
}

export interface ArenaData {
  meta: Meta;
  workloads: Workload[];
  chips: Record<string, Chip>;
}
