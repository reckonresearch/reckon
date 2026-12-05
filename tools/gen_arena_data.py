"""Build the data file the Chip Arena console renders.

WHY a frozen file rather than a live service. The console is a static site, and
a figure on it must be checkable against a record at a fixed commit. Every
number here is computed by this script from data/measured/ and from the same
fleet table and estimator the berth CLI uses, then written once. The page does
arithmetic on nothing.

Run from the repository root:
    python3 tools/gen_arena_data.py

Definitions, stated once so the page can quote them:

- A served token is one output token delivered inside the workload's declared
  first-token and per-token deadlines. A chip meets a deadline at a batch size
  when the slower of its records at that setting meets both bounds. With two
  records per setting, the slower record stands in for the 95th percentile.
- Cost per million served tokens is the chip's hourly price divided by the
  output tokens it delivers per hour at that batch size, from the slower
  record's time per output token. This is berth's own cost formula with a
  measured time in place of a predicted one.
- Each chip runs at the batch size, no larger than the workload's number of
  declared maximum per device, that is cheapest while meeting both deadlines.
- Measured and estimated rows are never ranked together. A measured first-token
  time includes waiting behind the other requests in the batch; berth's
  estimate is one request's service time. They are different quantities.
"""

import argparse
import datetime as dt
import json
import re
import math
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
BATCHES = [1, 4, 8, 16, 32]
PROMPT_BUCKETS = [512, 2048, 7680]
QUALITY_FLOOR = "bf16"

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


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def pinned_commit():
    """The newest published commit whose corpus matches the working tree.

    Links must open on GitHub, so they point at origin/main, and only if the
    corpus there is byte-identical to the one this file was built from.
    """
    ref = "origin/main"
    commit = git("rev-parse", ref)
    if subprocess.run(["git", "diff", "--quiet", ref, "--", "data/measured"],
                      cwd=ROOT).returncode != 0:
        sys.exit("data/measured differs from origin/main; links would not match")
    return commit


def price_history(commit):
    """For each chip: the date its hourly price last changed, and its line.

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
        line = next((i for i, l in enumerate(final, 1) if f'SiliconProfile("{name}"' in l), None)
        if line:
            result[name] = {"price_set": day,
                            "price_url": f"{REPO_URL}/blob/{commit}/berth/silicon.py#L{line}"}
    return result


def bucket(p):
    return min(PROMPT_BUCKETS, key=lambda b: abs(b - p))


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


def setting_records(cell, w, batch):
    return [r for r in cell["records"]
            if r["batch"] == batch and r["avg_output_tokens"] == w["output"]
            and bucket(r["avg_prompt_tokens"]) == w["prompt"]
            and abs(r["avg_prompt_tokens"] - w["prompt"]) <= 8]


def measured_row(cell, w, blob):
    price = FLEET[cell["silicon"]].base_price_hr
    tried = []
    for b in BATCHES:
        if b > w["max_batch"]:
            continue
        recs = setting_records(cell, w, b)
        if not recs:
            continue
        slow_ttft = max(r["measured_ttft_ms"] for r in recs)
        slow_tpot = max(r["measured_tpot_ms"] for r in recs)
        fast_tpot = min(r["measured_tpot_ms"] for r in recs)
        tried.append({
            "batch": b,
            "ttft_ms": slow_ttft, "tpot_ms": slow_tpot,
            "tokens_per_s": b / (slow_tpot / 1000.0),
            "cost": cost_per_m(price, 1, b, slow_tpot),
            "cost_low": cost_per_m(price, 1, b, fast_tpot),
            "meets": slow_ttft <= w["ttft_ms"] and slow_tpot <= w["tpot_ms"],
            "records": [{
                "line": r["_line"],
                "url": f"{blob}/{cell['file']}#L{r['_line']}",
                "prompt_tokens": r["avg_prompt_tokens"],
                "output_tokens": r["avg_output_tokens"],
                "batch": r["batch"],
                "ttft_ms": r["measured_ttft_ms"], "tpot_ms": r["measured_tpot_ms"],
                "on_time": (r["measured_ttft_ms"] <= w["ttft_ms"]
                            and r["measured_tpot_ms"] <= w["tpot_ms"]),
            } for r in recs],
        })
    if not tried:
        return None
    meeting = [t for t in tried if t["meets"]]
    chosen = min(meeting, key=lambda t: t["cost"]) if meeting else tried[0]
    reason = None
    if cell["precision"] != QUALITY_FLOOR:
        reason = (f"Runs {cell['precision']} weights. The declared quality floor "
                  f"is {QUALITY_FLOOR}, and quality was not measured.")
    elif not meeting:
        t = tried[0]  # the lowest batch is the fastest this chip gets
        misses = []
        if t["ttft_ms"] > w["ttft_ms"]:
            misses.append(f"first token {t['ttft_ms']:.0f} ms against "
                          f"{w['ttft_ms']} ms")
        if t["tpot_ms"] > w["tpot_ms"]:
            misses.append(f"{t['tpot_ms']:.1f} ms per token against "
                          f"{w['tpot_ms']} ms")
        reason = f"Cannot meet this deadline even at batch {t['batch']}: " + \
                 " and ".join(misses) + "."
    feasible = reason is None
    cheapest_any = min(tried, key=lambda t: t["cost"])
    return {
        "silicon": cell["silicon"], "cell": cell["cell"],
        "label": NAME[cell["silicon"]] + ("" if cell["precision"] == QUALITY_FLOOR
                                          else f", {cell['precision']}"),
        "vendor": VENDOR[cell["silicon"]], "provenance": "measured",
        "precision": cell["precision"], "identity": cell["identity"],
        "price_hr": price, "devices": 1, "feasible": feasible, "reason": reason,
        "batch": chosen["batch"],
        "cost": r4(chosen["cost"]), "cost_low": r4(chosen["cost_low"]),
        "ttft_ms": r4(chosen["ttft_ms"]), "tpot_ms": r4(chosen["tpot_ms"]),
        "tokens_per_s": r4(chosen["tokens_per_s"]),
        "records": chosen["records"],
        # Every record at every batch tried, so the page can show why this
        # batch was chosen: larger batches are cheaper until they run late.
        "ladder": [{"batch": t["batch"], "meets": t["meets"],
                    "cost": r4(t["cost"]), "records": t["records"]} for t in tried],
        "unconstrained": {"batch": cheapest_any["batch"],
                          "cost": r4(cheapest_any["cost"])},
        "command": (f"python3 tools/gen_arena_data.py --explain {w['id']} "
                    f"--cell {cell['cell']}"),
    }


def estimate_row(silicon, w):
    hw = FLEET[silicon]
    model = MODELS[w["model"]]
    best = None
    for b in BATCHES:
        if b > w["max_batch"]:
            continue
        sig = profile(WorkloadSpec(model=model, avg_prompt_tokens=w["prompt"],
                                   avg_output_tokens=w["output"], target_batch=b))
        e = estimate(sig, hw, hw.base_price_hr)
        if not e.feasible:
            continue
        cand = {"batch": b, "e": e,
                "meets": e.ttft_ms <= w["ttft_ms"] and e.tpot_ms <= w["tpot_ms"]}
        if best is None or (cand["meets"], -e.cost_per_mtok) > (best["meets"], -best["e"].cost_per_mtok):
            best = cand
    if best is None:
        return {"silicon": silicon, "label": NAME[silicon], "vendor": VENDOR[silicon],
                "provenance": "estimate", "feasible": False,
                "reason": "berth finds no layout of eight devices or fewer that "
                          "holds this model and context.",
                "price_hr": hw.base_price_hr}
    e, b = best["e"], best["batch"]
    return {
        "silicon": silicon, "label": NAME[silicon], "vendor": VENDOR[silicon],
        "provenance": "estimate", "price_hr": hw.base_price_hr,
        "devices": e.n_devices, "batch": b,
        "feasible": best["meets"],
        "reason": None if best["meets"] else "berth predicts it misses this deadline.",
        "cost": r4(e.cost_per_mtok), "ttft_ms": r4(e.ttft_ms),
        "tpot_ms": r4(e.tpot_ms), "tokens_per_s": r4(e.tokens_per_s),
        "command": (f"berth estimate --model {w['model']} --silicon {silicon} "
                    f"--batch {b} --prompt {w['prompt']} --output {w['output']} --json"),
    }


def rank_ranges(rows):
    """The ranks each chip could hold, given its cost range from two records."""
    for r in rows:
        lo, hi = r["cost_low"], r["cost"]
        better_surely = sum(1 for o in rows if o is not r and o["cost"] < lo)
        better_maybe = sum(1 for o in rows if o is not r and o["cost_low"] < hi)
        r["rank_range"] = [better_surely + 1, better_maybe + 1]


def build_workload(w, cells, blob):
    out = {k: v for k, v in w.items() if k != "unsupported"}
    out["prompt_tokens"] = out.pop("prompt")
    out["output_tokens"] = out.pop("output")
    if w.get("unsupported"):
        out.update(unsupported=w["unsupported"], ranked=[], unranked=[],
                   estimates=[], not_run=sorted(FLEET))
        return out
    measured = [measured_row(c, w, blob) for c in cells if c["model"] == w["model"]]
    measured = [m for m in measured if m]
    ranked = sorted([m for m in measured if m["feasible"]], key=lambda r: r["cost"])
    for i, r in enumerate(ranked, start=1):
        r["rank"] = i
        r["premium"] = r4(r["cost"] / ranked[0]["cost"])
    rank_ranges(ranked)
    unranked = sorted([m for m in measured if not m["feasible"]], key=lambda r: r["cost"])
    have = {m["silicon"] for m in measured if m["precision"] == QUALITY_FLOOR}
    estimates = sorted((estimate_row(s, w) for s in FLEET if s not in have),
                       key=lambda r: (not r["feasible"], r.get("cost") or 1e9))
    out.update(ranked=ranked, unranked=unranked, estimates=estimates,
               not_run=sorted(s for s in FLEET if s not in have))
    out["picks"] = picks(ranked, measured)
    out["runs"] = sum(len(c["records"]) for c in cells if c["model"] == w["model"])
    return out


def picks(ranked, measured):
    if not ranked:
        return None
    cheapest = ranked[0]
    fastest = min(ranked, key=lambda r: r["tpot_ms"])
    floor = [m for m in measured if m["precision"] == QUALITY_FLOOR]
    overall = min(floor, key=lambda m: m["unconstrained"]["cost"])
    return {"cheapest": cheapest["silicon"], "fastest": fastest["silicon"],
            "overall": overall["silicon"],
            "overall_cost": overall["unconstrained"]["cost"],
            "overall_batch": overall["unconstrained"]["batch"]}


def chips(cells, workloads, blob, prices):
    out = {}
    for name, hw in FLEET.items():
        mine = [c for c in cells if c["silicon"] == name]
        out[name] = {
            "silicon": name, "name": NAME[name], "vendor": VENDOR[name],
            "kind": KIND[hw.silicon_class], **prices[name],
            "memory_gb": hw.mem_gb, "price_hr": hw.base_price_hr,
            "measured": bool(mine),
            "runs": [{
                "cell": c["cell"], "model": c["model"], "precision": c["precision"],
                "precision_note": c["precision_note"], "identity": c["identity"],
                "records": len(c["records"]),
                "url": f"{blob}/{c['file']}",
                "batches": sorted({r["batch"] for r in c["records"]}),
                "prompt_tokens": sorted({r["avg_prompt_tokens"] for r in c["records"]}),
                "output_tokens": sorted({r["avg_output_tokens"] for r in c["records"]}),
            } for c in mine],
        }
    return out


def explain(wid, cell_name):
    """Print the arithmetic behind one measured row, record by record."""
    w = next(x for x in WORKLOADS if x["id"] == wid)
    cell = next(c for c in load_cells() if c["cell"] == cell_name)
    price = FLEET[cell["silicon"]].base_price_hr
    print(f"# {wid}: {w['prompt']} prompt tokens, {w['output']} output tokens, "
          f"batch up to {w['max_batch']} per device")
    print(f"# deadlines: first token {w['ttft_ms']} ms, {w['tpot_ms']} ms per token")
    print(f"# {cell['file']}  price ${price:.2f}/hr  (berth fleet reference rate)")
    for b in BATCHES:
        recs = setting_records(cell, w, b) if b <= w["max_batch"] else []
        for r in recs:
            print(f"L{r['_line']:<3} batch {b:>2}  ttft {r['measured_ttft_ms']:9.1f} ms  "
                  f"tpot {r['measured_tpot_ms']:7.2f} ms  "
                  f"${cost_per_m(price, 1, b, r['measured_tpot_ms']):.4f}/M tokens")
    row = measured_row(cell, w, "")
    print(f"# chosen batch {row['batch']}, slower record: ${row['cost']:.4f} per "
          f"million served tokens" if row["feasible"] else f"# {row['reason']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "arena/src/data/arena.json")
    ap.add_argument("--explain", metavar="WORKLOAD")
    ap.add_argument("--cell")
    args = ap.parse_args()
    if args.explain:
        explain(args.explain, args.cell)
        return
    commit = pinned_commit()
    blob = f"{REPO_URL}/blob/{commit}"
    cells = load_cells()
    workloads = [build_workload(w, cells, blob) for w in WORKLOADS]
    data = {
        "meta": {
            "commit": commit, "commit_short": commit[:7], "repo_url": REPO_URL,
            "tree_url": f"{REPO_URL}/tree/{commit}/data/measured",
            "consolidated": "2026-11-08",
            "built": dt.date.today().isoformat(),
            "quality_floor": QUALITY_FLOOR,
            "price_basis": "berth fleet reference on-demand rate, one device",
            "supplier": "Rented by Reckon Research. No hardware vendor supplied, "
                        "paid for or reviewed it.",
            "counts": {"records": sum(len(c["records"]) for c in cells),
                       "chips_measured": len({c["silicon"] for c in cells}),
                       "chips_known": len(FLEET),
                       "models_measured": len({c["model"] for c in cells}),
                       "runs": len(cells)},
        },
        "workloads": workloads,
        "chips": chips(cells, workloads, blob, price_history(commit)),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
