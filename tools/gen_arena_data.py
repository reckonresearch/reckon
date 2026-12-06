"""Build the data files the Chip Arena console renders.

WHY frozen files rather than a live service. The console is a static site, and
a figure on it must be checkable against a record at a fixed commit. This
script copies every measured record, every hourly price and every berth
estimate the console can show into JSON, once. The page then ranks those
records for whatever deadline the visitor sets, with the same rules this
script states and tests below; tools/gen_arena_data.py --explain prints the
same arithmetic in Python, record by record.

Run from the repository root:
    python3 tools/gen_arena_data.py

It writes three files:
    arena/src/data/arena.json        records, prices, presets, preset estimates
    arena/public/estimates.json      berth estimates for the custom form, loaded on demand
    arena/test/fixtures/boards.json  boards computed here, which the page's tests must match

Definitions, stated once so the page can quote them:

- A served token is one output token delivered inside the workload's declared
  first-token and per-token deadlines. A chip meets a deadline at a batch size
  when the slower of its records at that setting meets both bounds. With two
  records per setting, the slower record stands in for the 95th percentile.
- Cost per million served tokens is the chip's hourly price divided by the
  output tokens it delivers per hour at that batch size, from the slower
  record's time per output token. This is berth's own cost formula with a
  measured time in place of a predicted one.
- The hourly price is a dated quote from data/prices.json where one exists,
  and berth's list price otherwise, labeled as not a quote.
- Each chip runs at the batch size per device, no larger than the workload's
  declared maximum, that is cheapest while meeting both deadlines.
- Measured and estimated rows are never ranked together. A measured first-token
  time includes waiting behind the other requests in the batch; berth's
  estimate is one request's service time. They are different quantities.
"""

import argparse
import datetime as dt
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from berth.estimate import estimate  # noqa: E402
from berth.silicon import FLEET  # noqa: E402
from berth.workload import MODELS, WorkloadSpec, profile  # noqa: E402

REPO_URL = "https://github.com/reckonresearch/reckon"
MEASURED_DIR = ROOT / "data" / "measured"
PRICES_FILE = ROOT / "data" / "prices.json"
OUT_DATA = ROOT / "arena" / "src" / "data" / "arena.json"
OUT_GRID = ROOT / "arena" / "public" / "estimates.json"
OUT_FIXTURE = ROOT / "arena" / "test" / "fixtures" / "boards.json"

BATCHES = [1, 4, 8, 16, 32]
QUALITY_FLOOR = "bf16"
# A custom workload uses a measured setting only when its prompt and output
# lengths are each within this factor of the measured ones. Further away, it
# gets berth's estimates and no ranking.
SNAP_FACTOR = 2.0
# The lengths the custom form offers. berth is run at each, for every chip,
# model and batch size, so an estimate is never interpolated.
FORM_PROMPTS = [256, 512, 1024, 2048, 4096, 7680, 16384, 32768]
FORM_OUTPUTS = [64, 128, 256, 512, 1024]

VENDOR = {
    "h100-sxm": "NVIDIA", "h100-pcie": "NVIDIA", "h200-sxm": "NVIDIA",
    "b200": "NVIDIA", "a100-80g": "NVIDIA", "l40s": "NVIDIA",
    "mi300x": "AMD", "cpu-spr": "Intel", "tpu-v6e": "Google",
    "tpu-v5e": "Google", "trn1": "AWS", "trn2": "AWS",
}
NAME = {
    "h100-sxm": "NVIDIA H100 SXM", "h100-pcie": "NVIDIA H100 PCIe",
    "h200-sxm": "NVIDIA H200 SXM", "b200": "NVIDIA B200",
    "a100-80g": "NVIDIA A100 80GB", "l40s": "NVIDIA L40S",
    "mi300x": "AMD Instinct MI300X", "cpu-spr": "Intel Xeon Sapphire Rapids",
    "tpu-v6e": "Google TPU v6e", "tpu-v5e": "Google TPU v5e",
    "trn1": "AWS Trainium", "trn2": "AWS Trainium2",
}
KIND = {"gpu": "GPU", "cpu": "CPU", "tpu": "TPU", "neuron": "accelerator",
        "asic": "accelerator", "fpga": "FPGA"}

# The preset workloads. Deadlines are the declared service bounds for each
# use, set from what the use needs, not from what the corpus can meet.
WORKLOADS = [
    {"id": "voice-agent", "title": "Voice agent",
     "question": "Which chip is cheapest for a voice agent?",
     "blurb": "Short turns that must start speaking fast.",
     "model": "llama3-8b", "prompt": 512, "output": 128, "max_batch": 32,
     "ttft_ms": 300, "tpot_ms": 50},
    {"id": "code-completion", "title": "Code completion",
     "question": "Which chip is cheapest for code completion?",
     "blurb": "Medium context, short answers, tight first token.",
     "model": "llama3-8b", "prompt": 2048, "output": 128, "max_batch": 32,
     "ttft_ms": 500, "tpot_ms": 25},
    {"id": "long-context-rag", "title": "Long-context RAG",
     "question": "Which chip is cheapest for long-context retrieval?",
     "blurb": "Long retrieved context, longer answers.",
     "model": "llama3-8b", "prompt": 7680, "output": 256, "max_batch": 16,
     "ttft_ms": 2000, "tpot_ms": 50},
    {"id": "agentic-long-context", "title": "Agentic long context",
     "question": "Which chip is cheapest for an agent with a long context?",
     "blurb": "Very long context carried across agent steps.",
     "model": "llama3-8b", "prompt": 32768, "output": 512, "max_batch": 8,
     "ttft_ms": 8000, "tpot_ms": 40},
]

# Deadline pairs the fixture also checks, so the page's ranking is tested
# away from the presets as well as at them.
FIXTURE_DEADLINES = [(300, 10), (100, 50), (2000, 100), (500, 25), (8000, 200)]
FIXTURE_CUSTOM = [
    {"id": "custom", "model": "qwen3-30b-a3b", "prompt": 2048, "output": 256,
     "max_batch": 16, "ttft_ms": 1000, "tpot_ms": 40},
    {"id": "custom", "model": "llama3-8b", "prompt": 512, "output": 256,
     "max_batch": 4, "ttft_ms": 200, "tpot_ms": 30},
]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def pinned_commit():
    """The newest published commit whose corpus matches the working tree.

    Links must open on GitHub, so they point at origin/main, and only if the
    corpus there is byte-identical to the one this file was built from.
    """
    ref = "origin/main"
    try:
        commit = git("rev-parse", "--verify", "--quiet", ref)
    except subprocess.CalledProcessError:
        sys.exit("origin/main is not in this clone; run `git fetch origin main` first")
    if subprocess.run(["git", "diff", "--quiet", ref, "--", "data/measured"],
                      cwd=ROOT).returncode != 0:
        sys.exit("data/measured differs from origin/main; links would not match")
    return commit


def price_history(commit):
    """For each chip: the date its list price last changed, and its line.

    Walks every commit that touched berth/silicon.py up to the pinned commit
    and notes when each chip's base_price_hr value differs from the commit
    before. The date is that commit's author date.
    """
    pat = re.compile(r'SiliconProfile\("([a-z0-9-]+)".*?base_price_hr=([0-9.]+)', re.S)
    revs = git("log", "--reverse", "--format=%H %as", commit, "--", "berth/silicon.py").splitlines()
    seen, out = {}, {}
    for rev in revs:
        sha, day = rev.split()
        src = git("show", f"{sha}:berth/silicon.py")
        for m in pat.finditer(src.split("FLEET", 1)[-1]):
            name, price = m.group(1), float(m.group(2))
            if seen.get(name) != price:
                seen[name] = price
                out[name] = day
    final = git("show", f"{commit}:berth/silicon.py").splitlines()
    result = {}
    for name, day in out.items():
        line = next((i for i, text in enumerate(final, 1)
                     if f'SiliconProfile("{name}"' in text), None)
        if line:
            result[name] = {"date": day,
                            "url": f"{REPO_URL}/blob/{commit}/berth/silicon.py#L{line}"}
    return result


def load_quotes(path=PRICES_FILE):
    """data/prices.json, checked. A bad entry stops the build rather than
    silently falling back to a list price the reader thinks is a quote."""
    doc = json.loads(path.read_text())
    quotes = {}
    for q in doc.get("quotes", []):
        s = q.get("silicon")
        problems = []
        if s not in FLEET:
            problems.append("unknown silicon")
        if s in quotes:
            problems.append("a second quote for the same chip")
        if not q.get("provider"):
            problems.append("no provider")
        if not (isinstance(q.get("usd_per_hr"), (int, float)) and q["usd_per_hr"] > 0):
            problems.append("usd_per_hr must be a positive number")
        if not str(q.get("url", "")).startswith("https://"):
            problems.append("url must be https")
        try:
            dt.date.fromisoformat(q.get("date_quoted", ""))
        except (TypeError, ValueError):
            problems.append("date_quoted must be YYYY-MM-DD")
        if problems:
            sys.exit(f"{path.name}: {s}: " + "; ".join(problems))
        quotes[s] = q
    return quotes


def prices(history, quotes):
    """The hourly price each chip is ranked at, with where it came from."""
    out = {}
    for name, hw in FLEET.items():
        q = quotes.get(name)
        if q:
            out[name] = {"usd_per_hr": q["usd_per_hr"], "basis": "quote",
                         "provider": q["provider"], "tier": q.get("tier"),
                         "availability": q.get("availability"),
                         "note": q.get("note"), "url": q["url"],
                         "date": q["date_quoted"]}
        else:
            out[name] = {"usd_per_hr": hw.base_price_hr, "basis": "list",
                         "url": history[name]["url"], "date": history[name]["date"]}
    return out


def load_cells():
    manifest = json.loads((MEASURED_DIR / "manifest.json").read_text())
    cells = []
    for entry in manifest:
        path = ROOT / entry["file"]
        records = []
        for i, line in enumerate(path.read_text().splitlines(), start=1):
            if line.strip():
                r = json.loads(line)
                r["_line"] = i
                records.append(r)
        precision = entry["precision"][0]
        cells.append({
            "cell": path.stem, "file": entry["file"], "silicon": entry["silicon"],
            "model": entry["model"], "identity": entry["silicon_provenance"],
            "precision": "bf16" if precision.startswith("bf16") else precision,
            "precision_note": precision if precision != "bf16" else None,
            "records": records,
        })
    return cells


def cost_per_m(price_hr, devices, batch, tpot_ms):
    tokens_per_s = batch / (tpot_ms / 1000.0)
    return devices * price_hr / (tokens_per_s * 3600.0) * 1e6


def r4(x):
    return None if x is None or not math.isfinite(x) else round(x, 4)


def log_distance(a, b):
    return abs(math.log(a / b))


def snap(w, cells):
    """The measured prompt and output lengths a workload is read at.

    A preset is defined on a measured setting. A custom workload moves to the
    nearest measured setting for its model if both lengths are within
    SNAP_FACTOR of it, and the page says so. Otherwise there is none, and only
    estimates are shown.
    """
    pairs = sorted({(r["avg_prompt_tokens"], r["avg_output_tokens"])
                    for c in cells if c["model"] == w["model"] for r in c["records"]})
    if not pairs:
        return None
    # Runs record the same setting a few tokens apart (512, 513, 514).
    if any(abs(p - w["prompt"]) <= 8 and o == w["output"] for p, o in pairs):
        return {"prompt": w["prompt"], "output": w["output"]}
    lim = math.log(SNAP_FACTOR) + 1e-9
    near = [p for p in pairs if log_distance(p[0], w["prompt"]) <= lim
            and log_distance(p[1], w["output"]) <= lim]
    if not near:
        return None
    # Nearest in prompt, then output; a tie goes to the longer, slower setting.
    best = min(near, key=lambda p: (round(log_distance(p[0], w["prompt"]), 9),
                                    round(log_distance(p[1], w["output"]), 9),
                                    -p[0], -p[1]))
    prompt = min(p for p, o in pairs if o == best[1] and abs(p - best[0]) <= 8)
    return {"prompt": prompt, "output": best[1]}


def setting_records(cell, at, batch):
    """Records at one batch size and one measured setting. Measured prompt
    lengths vary by a few tokens between runs (512, 514), so a record belongs
    to the setting when it is within 8 tokens of it."""
    return [r for r in cell["records"]
            if r["batch"] == batch and r["avg_output_tokens"] == at["output"]
            and abs(r["avg_prompt_tokens"] - at["prompt"]) <= 8]


def measured_row(cell, w, at, price):
    tried = []
    for b in BATCHES:
        if b > w["max_batch"]:
            continue
        recs = setting_records(cell, at, b)
        if not recs:
            continue
        slow_ttft = max(r["measured_ttft_ms"] for r in recs)
        slow_tpot = max(r["measured_tpot_ms"] for r in recs)
        fast_tpot = min(r["measured_tpot_ms"] for r in recs)
        tried.append({
            "batch": b, "ttft_ms": slow_ttft, "tpot_ms": slow_tpot,
            "tokens_per_s": b / (slow_tpot / 1000.0),
            "cost": cost_per_m(price, 1, b, slow_tpot),
            "cost_low": cost_per_m(price, 1, b, fast_tpot),
            "meets": slow_ttft <= w["ttft_ms"] and slow_tpot <= w["tpot_ms"],
            "lines": [r["_line"] for r in recs],
        })
    if not tried:
        return None
    meeting = [t for t in tried if t["meets"]]
    chosen = min(meeting, key=lambda t: t["cost"]) if meeting else tried[0]
    if cell["precision"] != QUALITY_FLOOR:
        why = "quality"
    elif not meeting:
        why = "deadline"
    else:
        why = None
    cheapest_any = min(tried, key=lambda t: t["cost"])
    return {
        "silicon": cell["silicon"], "cell": cell["cell"],
        "precision": cell["precision"], "feasible": why is None, "why": why,
        "batch": chosen["batch"], "cost": chosen["cost"], "cost_low": chosen["cost_low"],
        "ttft_ms": chosen["ttft_ms"], "tpot_ms": chosen["tpot_ms"],
        "tokens_per_s": chosen["tokens_per_s"], "lines": chosen["lines"],
        "tried": tried,
        "unconstrained": {"batch": cheapest_any["batch"], "cost": cheapest_any["cost"]},
    }


def estimate_ladder(model, prompt, output, silicon, price):
    """berth's estimate at each batch size: [batch, devices, ttft, tpot,
    tokens/s, cost] or null where berth finds no layout that fits."""
    hw = FLEET[silicon]
    out = []
    for b in BATCHES:
        sig = profile(WorkloadSpec(model=MODELS[model], avg_prompt_tokens=prompt,
                                   avg_output_tokens=output, target_batch=b))
        e = estimate(sig, hw, price)
        out.append([b, e.n_devices, r4(e.ttft_ms), r4(e.tpot_ms), r4(e.tokens_per_s),
                    r4(e.cost_per_mtok)] if e.feasible else None)
    return out


def estimate_pick(ladder, w):
    """The batch an estimate row shows: the cheapest that berth predicts
    meets both deadlines, else the cheapest of those that fit."""
    best = None
    for step in ladder:
        if step is None or step[0] > w["max_batch"]:
            continue
        meets = step[2] <= w["ttft_ms"] and step[3] <= w["tpot_ms"]
        if best is None or (meets, -step[5]) > (best[1], -best[0][5]):
            best = (step, meets)
    return best


def rank_ranges(rows):
    """The ranks each chip could hold, given its cost range from two records."""
    for r in rows:
        lo, hi = r["cost_low"], r["cost"]
        better_surely = sum(1 for o in rows if o is not r and o["cost"] < lo)
        better_maybe = sum(1 for o in rows if o is not r and o["cost_low"] < hi)
        r["rank_range"] = [better_surely + 1, better_maybe + 1]


def board(w, cells, price_of):
    """One workload's board, in the projection the page's tests compare."""
    at = snap(w, cells)
    mine = [c for c in cells if c["model"] == w["model"]]
    measured = [m for m in (measured_row(c, w, at, price_of[c["silicon"]])
                            for c in mine) if m] if at else []
    ranked = sorted([m for m in measured if m["feasible"]], key=lambda r: r["cost"])
    for i, r in enumerate(ranked, start=1):
        r["rank"] = i
        r["premium"] = r["cost"] / ranked[0]["cost"]
    rank_ranges(ranked)
    unranked = sorted([m for m in measured if not m["feasible"]], key=lambda r: r["cost"])
    have = {m["silicon"] for m in measured if m["precision"] == QUALITY_FLOOR}
    estimates = []
    for s in FLEET:
        if s in have:
            continue
        pick = estimate_pick(estimate_ladder(w["model"], w["prompt"], w["output"],
                                             s, price_of[s]), w)
        estimates.append({"silicon": s, "batch": pick[0][0] if pick else None,
                          "feasible": bool(pick and pick[1]),
                          "cost": pick[0][5] if pick else None})
    estimates.sort(key=lambda r: (not r["feasible"], r["cost"] if r["cost"] is not None else 1e9))
    floor = [m for m in measured if m["precision"] == QUALITY_FLOOR]
    picks = None
    if ranked:
        fastest = min(ranked, key=lambda r: r["tpot_ms"])
        overall = min(floor, key=lambda m: m["unconstrained"]["cost"])
        picks = {"cheapest": ranked[0]["silicon"], "fastest": fastest["silicon"],
                 "overall": overall["silicon"],
                 "overall_batch": overall["unconstrained"]["batch"],
                 "overall_cost": r4(overall["unconstrained"]["cost"])}

    def proj(m):
        return {"cell": m["cell"], "feasible": m["feasible"], "why": m["why"],
                "batch": m["batch"], "cost": r4(m["cost"]), "cost_low": r4(m["cost_low"]),
                "ttft_ms": r4(m["ttft_ms"]), "tpot_ms": r4(m["tpot_ms"]),
                "lines": m["lines"], "rank": m.get("rank"),
                "premium": r4(m.get("premium")), "rank_range": m.get("rank_range")}
    return {"spec": {k: w[k] for k in ("model", "prompt", "output", "max_batch",
                                       "ttft_ms", "tpot_ms")},
            "at": at, "ranked": [proj(m) for m in ranked],
            "unranked": [proj(m) for m in unranked], "estimates": estimates,
            "not_run": sorted(s for s in FLEET if s not in have), "picks": picks}


def chips(cells, blob, price_of):
    out = {}
    for name, hw in FLEET.items():
        mine = [c for c in cells if c["silicon"] == name]
        out[name] = {
            "silicon": name, "name": NAME[name], "vendor": VENDOR[name],
            "kind": KIND[hw.silicon_class], "memory_gb": hw.mem_gb,
            "price": price_of[name], "measured": bool(mine),
            "runs": [{
                "cell": c["cell"], "model": c["model"], "precision": c["precision"],
                "precision_note": c["precision_note"], "identity": c["identity"],
                "records": len(c["records"]), "url": f"{blob}/{c['file']}",
                "batches": sorted({r["batch"] for r in c["records"]}),
                "prompt_tokens": sorted({r["avg_prompt_tokens"] for r in c["records"]}),
                "output_tokens": sorted({r["avg_output_tokens"] for r in c["records"]}),
            } for c in mine],
        }
    return out


def cells_out(cells, blob):
    def r6(x):
        return round(x, 6)
    return [{
        "cell": c["cell"], "silicon": c["silicon"], "model": c["model"],
        "precision": c["precision"], "precision_note": c["precision_note"],
        "identity": c["identity"], "file": c["file"], "url": f"{blob}/{c['file']}",
        # line, batch, prompt tokens, output tokens, first token ms, ms per token
        "records": [[r["_line"], r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"],
                     r6(r["measured_ttft_ms"]), r6(r["measured_tpot_ms"])]
                    for r in c["records"]],
    } for c in cells]


def estimate_table(specs, price_of):
    table = {}
    for model, prompt, output in specs:
        key = f"{model}|{prompt}|{output}"
        table[key] = {s: estimate_ladder(model, prompt, output, s, price_of[s]) for s in FLEET}
    return table


def spec_from_args(args):
    if args.explain and args.explain != "custom":
        w = dict(next(x for x in WORKLOADS if x["id"] == args.explain))
    else:
        w = {"id": "custom", "model": None, "prompt": None, "output": None,
             "max_batch": 32, "ttft_ms": None, "tpot_ms": None}
    for k in ("model", "prompt", "output", "max_batch", "ttft_ms", "tpot_ms"):
        v = getattr(args, k)
        if v is not None:
            w[k] = v
    missing = [k for k, v in w.items() if v is None]
    if missing:
        sys.exit("--explain custom needs " + ", ".join(f"--{k.replace('_', '-')}" for k in missing))
    return w


def explain(w, cell_name):
    """Print the arithmetic behind one measured row, record by record."""
    cells = load_cells()
    cell = next((c for c in cells if c["cell"] == cell_name), None)
    if cell is None:
        sys.exit(f"no cell {cell_name}; see data/measured/manifest.json")
    price = prices(price_history(git("rev-parse", "HEAD")), load_quotes())[cell["silicon"]]
    at = snap(w, cells)
    print(f"# {w['id']}: {w['model']}, {w['prompt']} prompt tokens, {w['output']} output tokens, "
          f"batch up to {w['max_batch']} per device")
    print(f"# deadlines: first token {w['ttft_ms']} ms, {w['tpot_ms']} ms per token")
    if at is None:
        print("# no measured setting within a factor of 2 of this workload; nothing to rank")
        return
    if (at["prompt"], at["output"]) != (w["prompt"], w["output"]):
        print(f"# read at the nearest measured setting: {at['prompt']} prompt tokens, "
              f"{at['output']} output tokens")
    src = (f"{price['provider']} quote, {price['date']}" if price["basis"] == "quote"
           else f"berth list price, not a quote, set {price['date']}")
    print(f"# {cell['file']}  price ${price['usd_per_hr']:.2f}/hr  ({src})")
    for b in BATCHES:
        recs = setting_records(cell, at, b) if b <= w["max_batch"] else []
        for r in recs:
            print(f"L{r['_line']:<3} batch {b:>2}  ttft {r['measured_ttft_ms']:9.1f} ms  "
                  f"tpot {r['measured_tpot_ms']:7.2f} ms  "
                  f"${cost_per_m(price['usd_per_hr'], 1, b, r['measured_tpot_ms']):.4f}/M tokens")
    row = measured_row(cell, w, at, price["usd_per_hr"])
    if row is None:
        print("# no records for this cell at this setting")
    elif row["feasible"]:
        print(f"# chosen batch {row['batch']}, slower record: "
              f"${row['cost']:.4f} per million served tokens")
    elif row["why"] == "quality":
        print(f"# not ranked: {cell['precision']} weights, below the {QUALITY_FLOOR} quality floor")
    else:
        print(f"# not ranked: misses the deadline even at batch {row['batch']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--explain", metavar="WORKLOAD",
                    help="print the arithmetic for one cell: a preset id, or custom")
    ap.add_argument("--cell")
    ap.add_argument("--model")
    ap.add_argument("--prompt", type=int)
    ap.add_argument("--output", type=int)
    ap.add_argument("--max-batch", type=int)
    ap.add_argument("--ttft", dest="ttft_ms", type=float)
    ap.add_argument("--tpot", dest="tpot_ms", type=float)
    args = ap.parse_args()
    if args.explain:
        explain(spec_from_args(args), args.cell)
        return
    commit = pinned_commit()
    blob = f"{REPO_URL}/blob/{commit}"
    cells = load_cells()
    price = prices(price_history(commit), load_quotes())
    price_of = {s: p["usd_per_hr"] for s, p in price.items()}
    quotes = sum(p["basis"] == "quote" for p in price.values())
    data = {
        "meta": {
            "commit": commit, "commit_short": commit[:7], "repo_url": REPO_URL,
            "tree_url": f"{REPO_URL}/tree/{commit}/data/measured",
            "consolidated": "2026-11-08",
            # The pinned commit's date, so the file is the same whenever it is rebuilt.
            "built": git("show", "-s", "--format=%as", commit),
            "quality_floor": QUALITY_FLOOR, "batches": BATCHES,
            "snap_factor": SNAP_FACTOR,
            "form": {"models": list(MODELS), "prompts": FORM_PROMPTS, "outputs": FORM_OUTPUTS},
            "price_basis": f"{quotes} dated quote{'' if quotes == 1 else 's'}, "
                           f"berth list price for the rest; one device",
            "supplier": "Rented by Reckon Research. No hardware vendor supplied, "
                        "paid for or reviewed it.",
            "counts": {"records": sum(len(c["records"]) for c in cells),
                       "chips_measured": len({c["silicon"] for c in cells}),
                       "chips_known": len(FLEET),
                       "models_measured": len({c["model"] for c in cells}),
                       "runs": len(cells)},
        },
        "presets": [{"id": w["id"], "title": w["title"], "question": w["question"],
                     "blurb": w["blurb"], "model": w["model"], "prompt_tokens": w["prompt"],
                     "output_tokens": w["output"], "max_batch": w["max_batch"],
                     "ttft_ms": w["ttft_ms"], "tpot_ms": w["tpot_ms"]} for w in WORKLOADS],
        "cells": cells_out(cells, blob),
        "chips": chips(cells, blob, price),
        "estimates": estimate_table({(w["model"], w["prompt"], w["output"]) for w in WORKLOADS},
                                    price_of),
    }
    grid = estimate_table([(m, p, o) for m in MODELS for p in FORM_PROMPTS for o in FORM_OUTPUTS],
                          price_of)
    fixture = []
    for w in WORKLOADS:
        fixture.append(board(w, cells, price_of))
        for ttft, tpot in FIXTURE_DEADLINES:
            fixture.append(board({**w, "ttft_ms": ttft, "tpot_ms": tpot}, cells, price_of))
    for w in FIXTURE_CUSTOM:
        fixture.append(board(w, cells, price_of))
    for path, doc in ((OUT_DATA, data), (OUT_GRID, grid), (OUT_FIXTURE, fixture)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(f"wrote {shown} ({path.stat().st_size // 1024} KB)", file=sys.stderr)


if __name__ == "__main__":
    main()
