"""B1 registered analysis: MoE decode term, dense control on the same box.

Frozen with registrations/B1_MOE_DENSE_CONTROL.md. Do not edit after the
registration commit. Any change after that commit makes the run exploratory.

Usage:
    python b1_analyze.py --repo <reckon checkout at the registered SHA> \
        --dense1 d1.jsonl --moe m.jsonl --dense2 d2.jsonl

Predictions use the a100-80g FLEET priors at the registered SHA with no
fitting. Every threshold below is copied from the registration file.
"""
import argparse
import json
import statistics as st
import sys

PRIMARY_BATCHES = (1, 4, 8)
GATE = 0.15                      # standing gate, published before the P0 run
H2_DRIFT = 0.05
H3_KAPPA1 = (1.45, 1.75)
H4_MIN_RATIO = 1.30
H5_MIN_RATIO = 1.25
T0_LADDER = {1: 1.606, 4: 2.741, 8: 2.092}   # frozen from the existing cell


def load(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def per_config(rows, model, hw, mods):
    """Median over reps of (measured, predicted, kappa) per (batch, prompt, output)."""
    WorkloadSpec, profile = mods
    eff_bw = hw.hbm_bw_tbs * 1e12 * hw.bw_eff
    active = model.active_params_b * 1e9 * model.bytes_per_param
    groups = {}
    for r in rows:
        key = (r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"])
        groups.setdefault(key, []).append(r["measured_tpot_ms"] / 1e3)
    out = {}
    for (batch, prompt, output), meas in groups.items():
        sig = profile(WorkloadSpec(model, prompt, output, batch))
        kv = sig.batch * sig.avg_context * model.kv_bytes_per_token
        m = st.median(meas)
        out[(batch, prompt, output)] = {
            "meas": m, "kv": kv, "active": active, "eff_bw": eff_bw,
            "ratio": m / ((active + kv) / eff_bw),
            "kappa": (m * eff_bw - kv) / active,
        }
    return out


def by_batch(cfg, field):
    res = {}
    for (batch, _p, _o), v in cfg.items():
        res.setdefault(batch, []).append(v[field])
    return {b: st.median(v) for b, v in sorted(res.items())}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--repo", required=True)
    p.add_argument("--dense1", required=True)
    p.add_argument("--moe", required=True)
    p.add_argument("--dense2", required=True)
    p.add_argument("--dense-model", default="llama3-8b")
    p.add_argument("--moe-model", default="qwen3-30b-a3b")
    a = p.parse_args(argv)
    sys.path.insert(0, a.repo)
    from berth.silicon import FLEET
    from berth.workload import MODELS, WorkloadSpec, profile

    hw = FLEET["a100-80g"]
    mods = (WorkloadSpec, profile)
    d1 = per_config(load(a.dense1), MODELS[a.dense_model], hw, mods)
    d2 = per_config(load(a.dense2), MODELS[a.dense_model], hw, mods)
    mo = per_config(load(a.moe), MODELS[a.moe_model], hw, mods)
    rd1, rd2, rm = by_batch(d1, "ratio"), by_batch(d2, "ratio"), by_batch(mo, "ratio")
    km = by_batch(mo, "kappa")
    results = {}

    results["H1 dense inside gate, both runs"] = all(
        abs(r[b] - 1) <= GATE for r in (rd1, rd2) for b in PRIMARY_BATCHES)
    results["H2 no drift across the bracket"] = all(
        abs(rd2[b] / rd1[b] - 1) <= H2_DRIFT for b in PRIMARY_BATCHES)
    results["H3 kappa at batch 1 replicates"] = H3_KAPPA1[0] <= km[1] <= H3_KAPPA1[1]
    dense_mean_1 = (rd1[1] + rd2[1]) / 2
    results["H4 excess is MoE-specific"] = rm[1] / dense_mean_1 >= H4_MIN_RATIO
    results["H5 excess grows with batch"] = km[4] / km[1] >= H5_MIN_RATIO

    worst = {}
    for b in PRIMARY_BATCHES:
        apes = []
        for (batch, _p, _o), v in mo.items():
            if batch == b:
                pred = (T0_LADDER[b] * v["active"] + v["kv"]) / v["eff_bw"]
                apes.append(abs(pred / v["meas"] - 1))
        worst[b] = (st.median(apes), max(apes))
    results["H6 frozen term T0 inside gate"] = all(worst[b][0] <= GATE for b in PRIMARY_BATCHES)

    print("dense measured/predicted by batch, run 1:", {b: round(v, 3) for b, v in rd1.items()})
    print("dense measured/predicted by batch, run 2:", {b: round(v, 3) for b, v in rd2.items()})
    print("MoE   measured/predicted by batch:       ", {b: round(v, 3) for b, v in rm.items()})
    print("MoE   kappa by batch:                    ", {b: round(v, 3) for b, v in km.items()})
    print("T0 median and max APE by batch:          ",
          {b: (round(m, 3), round(x, 3)) for b, (m, x) in worst.items()})
    print()
    for name, ok in results.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
