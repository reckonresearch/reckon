"""B17: per-record repeatability fields (D-30, TDD-SND-002 v0.3).

The ranking metric is cost per million output tokens at an operating point,
at the record's own dated price, from the decode rate (batch / TPOT).
TTFT and the TTFT and TPOT spreads are stored as diagnostics and never
enter the interval or the rank.

Per record (one configuration, one session, n repetitions under identical
conditions):

    spread_rel = (max - min) / median
    se         = 1.2533 * (spread_rel / d2(n)) / sqrt(n)
    half_width = max(floor, 2 * se)
    interval   = median * (1 - half_width), median * (1 + half_width)

floor comes from the family's measured session drift (bench/drift.py):
floor = 2.5% + 1.25 x tau_ucl. A record with spread_rel above 40% is flagged
unstable. A record with fewer than five repetitions is shown, labeled, not
ranked, and its interval is the floor alone (interval_basis floor_only).

Output follows the console contract the chip-arena data build reads (D17a
audit, Dec 17): median, half_width, interval_low, interval_high,
interval_basis in {se, floor, floor_only}, flags as a list ([] when none).
Drift belongs in the sidecar, per family. Imports nothing from berth.
"""

from __future__ import annotations

import math
import statistics

RULE_VERSION = "D-30/TDD-SND-002-v0.3"
UNSTABLE_THRESHOLD = 0.40
MIN_REPS = 5
D2 = {5: 2.326, 6: 2.534, 7: 2.704, 8: 2.847, 9: 2.970, 10: 3.078}
SE_CONST = 1.2533
FLOOR_BASE = 0.025
FLOOR_SLOPE = 1.25
UNRANKED_ABOVE = 0.25


def floor_from_tau(tau_ucl: float) -> float:
    return FLOOR_BASE + FLOOR_SLOPE * tau_ucl


def d2(n: int) -> float:
    if n in D2:
        return D2[n]
    if n > 10:
        # Registered table stops at 10; more repetitions use d2(10), which
        # overstates se slightly (d2 grows with n). Conservative, never narrower.
        return D2[10]
    raise ValueError(f"d2 undefined for n={n}")


def cost_per_mtok(price_hr: float, batch: int, tpot_ms: float) -> float:
    """Cost per million output tokens at an operating point, from the
    steady-state decode rate: batch tokens per TPOT step.

    TTFT is excluded on purpose. M2 Phase 5 makes TTFT a diagnostic that
    never moves rank, and a wall-time cost would carry TTFT into the median.
    """
    tokens_per_hr = batch * 3600.0 / (tpot_ms / 1000.0)
    return price_hr / tokens_per_hr * 1e6


def spread_rel(values) -> float:
    med = statistics.median(values)
    return (max(values) - min(values)) / med


def interval_fields(values, floor: float | None) -> dict:
    """median, spread, se, half_width, interval and basis for one record.

    floor None means the family has no drift study. The record is then
    unranked ("drift_not_measured"), and its interval uses the floor line at
    tau = 0, the narrowest floor the rule can select.
    """
    n = len(values)
    med = statistics.median(values)
    sp = spread_rel(values) if n >= 2 else 0.0
    f = floor if floor is not None else floor_from_tau(0.0)
    if n < MIN_REPS:
        se, half, basis = None, f, "floor_only"
    else:
        se = SE_CONST * (sp / d2(n)) / math.sqrt(n)
        half = max(f, 2 * se)
        basis = "se" if 2 * se > f else "floor"
    return {"median": med, "n_reps": n, "spread_rel": sp, "se": se,
            "floor": f, "half_width": half,
            "interval_low": med * (1 - half), "interval_high": med * (1 + half),
            "interval_basis": basis, "threshold": UNSTABLE_THRESHOLD,
            "rule_version": RULE_VERSION}


def record_flags(stats: dict, *, drift_measured: bool, family_unranked: bool,
                 quality: dict | None, identity_level: str) -> list:
    flags = []
    if stats["n_reps"] < MIN_REPS:
        flags.append("too_few_repetitions")
    if stats["spread_rel"] > UNSTABLE_THRESHOLD:
        flags.append("unstable")
    if not drift_measured:
        flags.append("drift_not_measured")
    elif family_unranked:
        flags.append("family_floor_above_25pct")
    if quality is None or quality.get("state") != "evaluated":
        flags.append("quality_not_evaluated")
    elif not quality.get("meets_floor"):
        flags.append("below_quality_floor")
    if identity_level != "detected":
        flags.append("identity_not_detected")
    return flags


def build_record(config: dict, reps: list, *, price_hr: float, price_basis: str,
                 drift: dict | None, quality: dict | None, identity_level: str,
                 model_revision: str | None) -> dict:
    """One console record for one configuration.

    reps: dicts with ttft_ms and tpot_ms (one per repetition, all under the
    same conditions). drift: {"tau_ucl", "floor"} for the family, or None.
    """
    costs = [cost_per_mtok(price_hr, config["batch"], r["tpot_ms"]) for r in reps]
    floor = drift["floor"] if drift else None
    st = interval_fields(costs, floor)
    family_unranked = bool(drift) and drift["floor"] > UNRANKED_ABOVE
    flags = record_flags(st, drift_measured=drift is not None,
                         family_unranked=family_unranked, quality=quality,
                         identity_level=identity_level)
    ttft = [r["ttft_ms"] for r in reps]
    tpot = [r["tpot_ms"] for r in reps]
    return {
        **config,
        "metric": "cost_per_mtok_output",
        **st,
        "tau": drift["tau_ucl"] if drift else None,
        "flags": flags,
        "ranked": not flags,
        "price_hr": price_hr,
        "price_basis": price_basis,
        "quality_eval": quality if quality is not None else {"state": "not_evaluated"},
        "meets_floor": bool(quality and quality.get("state") == "evaluated"
                            and quality.get("meets_floor")),
        "identity_level": identity_level,
        "model_revision": model_revision,
        "diagnostics": {
            "ttft_ms_median": statistics.median(ttft),
            "ttft_spread_rel": spread_rel(ttft) if len(ttft) > 1 else 0.0,
            "tpot_ms_median": statistics.median(tpot),
            "tpot_spread_rel": spread_rel(tpot) if len(tpot) > 1 else 0.0,
        },
    }


def group_traces(traces) -> dict:
    """Group sounding TraceRecords (or dicts) by configuration.

    A configuration is (batch, requested prompt, output). sounding records
    the server-reported prompt length, which can differ by a token or two
    between repetitions; the configuration key rounds it to the nearest 64.
    """
    out: dict = {}
    for t in traces:
        d = t if isinstance(t, dict) else t.__dict__
        key = (d["batch"], int(round(d["avg_prompt_tokens"] / 64.0) * 64),
               d["avg_output_tokens"])
        out.setdefault(key, []).append({"ttft_ms": d["measured_ttft_ms"],
                                        "tpot_ms": d["measured_tpot_ms"]})
    return out
