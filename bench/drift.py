"""B17 session drift: tau_ucl and the tolerance floor per family.

Registered in registrations/B17_DRIFT.md, which this script implements
exactly. It is committed before any drift session runs.

Input: a sessions root holding one directory per session, each written by
bench/ranked_session.py:

    <root>/<cell>/<session_id>/session.json   sidecar: cell, family, date,
                                              node_id, conditions, conditions_hash
    <root>/<cell>/<session_id>/records.jsonl  one record per configuration,
                                              with its repetition medians

Estimator, per family:

    x[c, s]  = log(session median of the ranking metric), configurations
               paired across the cell's sessions and averaged in log space
               so cells weigh equally
    se[c, s] = 1.2533 * (spread_rel / d2(n)) / sqrt(n), combined over the
               averaged configurations
    df       = cells * (sessions - 1)
    S_b2     = sum over c, s of (x[c, s] - mean_s x[c, .])^2 / df
    tau_ucl  = sqrt(max(0, df * S_b2 / chi2_quantile(0.05, df) - mean(se^2)))
    floor    = 0.025 + 1.25 * tau_ucl; unranked if floor > 0.25

Rules enforced before any statistic:
- A session whose conditions (everything except session id, date and node)
  differ from its cell's registered conditions is invalid and excluded.
  A session with no model_revision cannot match and is excluded.
- A configuration absent from some of a cell's sessions is reported and
  excluded from that cell. Nothing is imputed.
- Falsification: a session median more than 25% from its cell mean is
  listed with its conditions. A changed condition already made it invalid;
  an unchanged one stays in.

Standard library only. Imports nothing from berth.

    python -m bench.drift --root data/ranked --family nvidia --out results/b17_drift
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

from bench.repeatability import (
    SE_CONST,
    UNRANKED_ABOVE,
    d2,
    floor_from_tau,
)

ALPHA = 0.05
OUTLIER = 0.25
# Fields of the sidecar's conditions that identify a session rather than
# describe it. Everything else must match across a cell's sessions.
SESSION_ONLY = ("session_id", "date", "node_id", "started_utc", "finished_utc")

# Family membership for the drift study (registrations/B17_DRIFT.md).
FAMILIES = {
    "nvidia": ["a100-80g_llama3-8b", "l40s_llama3-8b", "h100-pcie_llama3-8b"],
    "amd": ["mi300x_llama3-8b"],
}


# ----------------------------------------------------- chi-square quantile

def _gammainc_lower_reg(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x): series below a + 1,
    continued fraction above (Numerical Recipes 6.2)."""
    if x <= 0:
        return 0.0
    lg = math.lgamma(a)
    if x < a + 1:
        term = total = 1.0 / a
        ap = a
        for _ in range(10_000):
            ap += 1
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return total * math.exp(-x + a * math.log(x) - lg)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return 1.0 - math.exp(-x + a * math.log(x) - lg) * h


def chi2_cdf(x: float, df: int) -> float:
    return _gammainc_lower_reg(df / 2.0, x / 2.0)


def chi2_quantile(p: float, df: int) -> float:
    """Lower-tail quantile by bisection on the CDF, to 1e-12."""
    lo, hi = 0.0, max(1.0, df * 10.0)
    while chi2_cdf(hi, df) < p:
        hi *= 2
    for _ in range(200):
        mid = (lo + hi) / 2
        if chi2_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return (lo + hi) / 2


# ------------------------------------------------------------- estimator

def tau_ucl(x: list, se: list) -> dict:
    """x, se: per cell, a list of per-session values (log medians, se).

    Every cell must have at least two sessions.
    """
    df = sum(len(row) - 1 for row in x)
    if df <= 0:
        raise ValueError("need at least two sessions in some cell")
    ss = 0.0
    for row in x:
        m = statistics.fmean(row)
        ss += sum((v - m) ** 2 for v in row)
    s_b2 = ss / df
    mean_se2 = statistics.fmean(v * v for row in se for v in row)
    q = chi2_quantile(ALPHA, df)
    tau = math.sqrt(max(0.0, df * s_b2 / q - mean_se2))
    floor = floor_from_tau(tau)
    return {"df": df, "S_b2": s_b2, "chi2_q05": q, "mean_se2": mean_se2,
            "tau_ucl": tau, "floor": floor, "unranked": floor > UNRANKED_ABOVE}


def session_se(spread_rel: float, n: int) -> float:
    return SE_CONST * (spread_rel / d2(n)) / math.sqrt(n)


# --------------------------------------------------------------- reading

def conditions_hash(conditions: dict) -> str:
    kept = {k: v for k, v in sorted(conditions.items()) if k not in SESSION_ONLY}
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()


def config_key(rec: dict) -> str:
    return f"b{rec['batch']}_p{rec['prompt']}_o{rec['output']}"


def load_sessions(root: Path, cell: str) -> list:
    out = []
    base = Path(root) / cell
    if not base.is_dir():
        return out
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        side = d / "session.json"
        recs = d / "records.jsonl"
        if not side.exists() or not recs.exists():
            continue
        meta = json.loads(side.read_text())
        records = [json.loads(line) for line in recs.read_text(encoding="utf-8").split("\n")
                   if line.strip()]
        out.append({"dir": str(d), "meta": meta, "records": records})
    return out


def analyze_cell(cell: str, sessions: list, registered: dict | None) -> dict:
    """Validate sessions, pair configurations, reduce to x and se per session."""
    excluded, kept = [], []
    # Without registered conditions, the cell's first session that carries a
    # model revision is the reference every later session must match.
    if registered is None:
        first = next((s for s in sessions
                      if (s["meta"].get("conditions") or {}).get("model_revision")), None)
        registered = (first["meta"]["conditions"] if first else None)
    want = conditions_hash(registered) if registered else None
    for s in sessions:
        cond = s["meta"].get("conditions") or {}
        sid = s["meta"].get("session_id", s["dir"])
        if not cond.get("model_revision"):
            excluded.append({"session": sid, "reason": "no model_revision; conditions "
                             "cannot match the registered conditions"})
            continue
        h = conditions_hash(cond)
        if want is not None and h != want:
            diff = sorted(k for k in set(cond) | set(registered)
                          if k not in SESSION_ONLY and cond.get(k) != registered.get(k))
            excluded.append({"session": sid, "reason": "conditions differ: " + ", ".join(diff)})
            continue
        kept.append(s)
    dates = [s["meta"].get("date") for s in kept]
    notes = []
    if len(set(dates)) != len(dates):
        notes.append("two or more sessions share a calendar day")

    by_session = [{config_key(r): r for r in s["records"]} for s in kept]
    all_keys = set().union(*by_session) if by_session else set()
    common = set.intersection(*(set(b) for b in by_session)) if by_session else set()
    dropped = sorted(all_keys - common)

    x, se, rows = [], [], []
    for s, recs in zip(kept, by_session, strict=True):
        keys = sorted(common)
        if not keys:
            continue
        logs = [math.log(recs[k]["median"]) for k in keys]
        ses = [session_se(recs[k]["spread_rel"], recs[k]["n_reps"]) for k in keys]
        xv = statistics.fmean(logs)
        sev = math.sqrt(sum(v * v for v in ses)) / len(ses)
        x.append(xv)
        se.append(sev)
        rows.append({"session": s["meta"].get("session_id"), "date": s["meta"].get("date"),
                     "node_id": s["meta"].get("node_id"), "x": xv, "se": sev,
                     "conditions": s["meta"].get("conditions")})
    outliers = []
    if x:
        m = statistics.fmean(x)
        for r in rows:
            dev = math.exp(r["x"] - m) - 1
            if abs(dev) > OUTLIER:
                outliers.append({"session": r["session"], "deviation": dev,
                                 "conditions": r["conditions"],
                                 "action": "kept: conditions unchanged"})
    return {"cell": cell, "sessions": rows, "excluded_sessions": excluded,
            "excluded_configurations": dropped, "paired_configurations": len(common),
            "outliers_over_25pct": outliers, "notes": notes, "x": x, "se": se}


def analyze_family(family: str, root: Path, registered: dict | None = None,
                   cells: list | None = None) -> dict:
    cells = cells or FAMILIES[family]
    per_cell = []
    for c in cells:
        reg = (registered or {}).get(c)
        per_cell.append(analyze_cell(c, load_sessions(root, c), reg))
    usable = [c for c in per_cell if len(c["x"]) >= 2]
    result = {"family": family, "cells": [{k: v for k, v in c.items() if k not in ("x", "se")}
                                          for c in per_cell]}
    if not usable:
        result["status"] = "drift not measured"
        return result
    est = tau_ucl([c["x"] for c in usable], [c["se"] for c in usable])
    result.update(est)
    result["status"] = "unranked" if est["unranked"] else "measured"
    result["cells_used"] = [c["cell"] for c in usable]
    return result


def table(result: dict) -> str:
    lines = [f"# B17 drift: {result['family']}", ""]
    if result.get("status") == "drift not measured":
        lines.append("Status: drift not measured. Rows in this family are unranked.")
    else:
        lines += [f"- tau_ucl: {result['tau_ucl']:.4f} (DERIVED)",
                  f"- floor: {result['floor']:.4f} (DERIVED)",
                  f"- df: {result['df']}, S_b2: {result['S_b2']:.6g}, "
                  f"chi2 0.05 quantile: {result['chi2_q05']:.4f}",
                  f"- status: {result['status']}"]
    lines += ["", "| cell | session | date | node | log median | se |",
              "|---|---|---|---|---|---|"]
    for c in result["cells"]:
        for s in c["sessions"]:
            lines.append(f"| {c['cell']} | {s['session']} | {s['date']} | {s['node_id']} "
                         f"| {s['x']:.5f} | {s['se']:.5f} |")
    lines += ["", "Excluded:"]
    for c in result["cells"]:
        for e in c["excluded_sessions"]:
            lines.append(f"- {c['cell']} session {e['session']}: {e['reason']}")
        for k in c["excluded_configurations"]:
            lines.append(f"- {c['cell']} configuration {k}: not present in every session")
        for o in c["outliers_over_25pct"]:
            lines.append(f"- {c['cell']} session {o['session']}: {o['deviation']:+.1%} "
                         f"from cell mean, {o['action']}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--family", required=True, choices=sorted(FAMILIES))
    p.add_argument("--registered", type=Path,
                   help="JSON: cell -> registered conditions")
    p.add_argument("--out", type=Path, default=Path("results/b17_drift"))
    a = p.parse_args(argv)
    reg = json.loads(a.registered.read_text()) if a.registered else None
    res = analyze_family(a.family, a.root, reg)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{a.family}.json").write_text(json.dumps(res, indent=1) + "\n")
    (a.out / f"{a.family}.md").write_text(table(res))
    print(table(res))


if __name__ == "__main__":
    main()
