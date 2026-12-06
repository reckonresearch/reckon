"""B16 analysis: the batched-prefill term for first-token time above batch 1.

The registered analysis for registrations/B16_PREFILL_BATCH_TERM.md. This
script is committed before that registration, and the registration before any
confirmatory data exists. Nothing here changes what berth predicts.

Per cell:
  1. Fit floor F (ms) and rate R (tokens/s) by least squares on the batch 1
     rows only, as TTFT = F + p / R. A cell with fewer than two prompt lengths
     at batch 1 is refused, never fitted.
  2. Predict every configuration above batch 1 under
       T_A = F + b * p / R              (batch prefilled together)
       T_B = F + ((b + 1) / 2) * p / R  (prompts prefilled one after another)
       T_1 = F + p / R                  (the same fit, no batch term)
       T_0 = berth.estimate ttft_ms     (shipped behavior, FLEET priors as
                                         committed, no cell-specific fitting)
     T_A, T_B and T_1 share one F and one R per cell. T_0 is printed for
     reference and enters no pass rule.
  3. Print median and worst absolute percentage error per form, the count of
     configurations, and pass or fail for P1 to P4. P3 compares a form
     against T_1.
  4. Label the residual over the batch 1 fit as a slope or a step in the
     batched tokens b * p (registration section 5). The label enters no pass
     rule.

Error is taken per configuration (batch, prompt, output) against the median of
its repetitions, since each record already stores a median across the streams
of one batch.

Standard library only. berth is imported inside `_berth_baseline` alone, and
supplies the silicon and model specifications for exactly two things: the
T_0 reference and the peak prefill rate.

Usage:
    python registrations/b16_analyze.py DATA_DIR [--read exploratory]
        [--max-num-seqs 64]

With --read confirmatory, P2 is read only when at least two cells pass P1
and no cell in the directory fails P1 or is excluded; otherwise P2 prints as
"not read". P3 is read only when P2 is read.

Exit 0 always on a completed read: a failed hypothesis is a result, not an
error. Exit 2 when the directory holds no cell.
"""

import argparse
import glob
import json
import math
import os
import statistics
import sys
from dataclasses import dataclass, field

# Thresholds. Fixed by the registration. TOL equals bench/validate.py TOL; a
# test holds the two equal so neither moves alone.
TOL = 0.15                 # P2 and P4 median error ceiling
WORST_TOL = 2 * TOL        # P2 worst-configuration ceiling
P1_MEDIAN = 0.05           # P1 batch 1 fit median error ceiling
P4_MIN_CELLS = 4           # P4: cells of the five bf16 Llama-3-8B cells
P2_MIN_CELLS = 2           # confirmatory P2: both dense sweeps

# A batch at or above this fraction of the server's sequence limit is printed
# separately and enters no pass rule (registration section 5).
NEAR_LIMIT_FRACTION = 0.9

# Residual label. A step wins when its squared error is under this share of
# the best straight line's. Descriptive; enters no pass rule (section 5).
STEP_SSE_RATIO = 0.25

FORMS = ("T_A", "T_B", "T_1", "T_0")
CANDIDATE_FORMS = ("T_A", "T_B")         # the forms P2 to P4 judge
FITTED_FORMS = ("T_A", "T_B", "T_1")     # share the cell's one F and one R


class InsufficientPromptLengths(ValueError):
    """Raised when a cell has fewer than two prompt lengths at batch 1."""


@dataclass
class Cell:
    name: str
    silicon: str
    model: str
    precision: str                       # "bf16", "fp8", ... as recorded
    weight_bytes: float
    prefix_caching: bool | None          # None: not recorded
    rows: list = field(default_factory=list)


@dataclass
class Fit:
    floor_ms: float
    rate_tok_s: float                    # inf or negative when slope <= 0
    n_rows: int
    n_prompts: int
    median_err: float


@dataclass
class FormResult:
    n_configs: int
    median_err: float | None
    worst_err: float | None


@dataclass
class CellResult:
    cell: Cell
    refused: str = ""                    # nonempty: no fit, reason given
    excluded: str = ""                   # nonempty: fitted, excluded from P2-P4
    fit: Fit | None = None
    peak_tok_s: float | None = None
    p1: bool = False
    p1_reason: str = ""
    forms: dict = field(default_factory=dict)        # form -> FormResult
    near_limit: dict = field(default_factory=dict)   # form -> FormResult
    p2: dict = field(default_factory=dict)
    p3: dict = field(default_factory=dict)
    p4: dict = field(default_factory=dict)
    residual: str = ""


# --------------------------------------------------------------------------
# Loading


def _precision_from_manifest(data_dir):
    path = os.path.join(data_dir, "manifest.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        entries = json.load(f)
    out = {}
    for e in entries:
        prec = e.get("precision") or []
        out[os.path.basename(e.get("file", ""))] = prec[0] if prec else ""
    return out


def _weight_bytes(precision):
    return 1.0 if precision.startswith("fp8") else 2.0


def load_cells(data_dir):
    """One cell per (file, silicon, model). Precision from the file's sidecar,
    else manifest.json, else the record's w_bytes, else bf16, the harness
    default. Caching state from the sidecar, else not recorded."""
    manifest = _precision_from_manifest(data_dir)
    cells = {}
    for path in sorted(glob.glob(os.path.join(data_dir, "*.jsonl"))):
        base = os.path.basename(path)
        stem = base[: -len(".jsonl")]
        meta = {}
        if os.path.exists(path + ".meta.json"):
            with open(path + ".meta.json") as f:
                meta = json.load(f)
        with open(path) as f:
            records = [json.loads(line) for line in f if line.strip()]
        for r in records:
            key = (stem, r["silicon"], r["model_name"])
            if key not in cells:
                if "weight_bytes" in meta:
                    wb = float(meta["weight_bytes"])
                    prec = "fp8" if wb <= 1.0 else "bf16"
                elif base in manifest:
                    prec = manifest[base]
                    wb = _weight_bytes(prec)
                elif "w_bytes" in r:
                    wb = float(r["w_bytes"])
                    prec = "fp8" if wb <= 1.0 else "bf16"
                else:
                    prec, wb = "bf16(assumed)", 2.0
                cells[key] = Cell(name=stem, silicon=r["silicon"],
                                  model=r["model_name"], precision=prec,
                                  weight_bytes=wb,
                                  prefix_caching=meta.get("prefix_caching"))
            cells[key].rows.append(r)
    out = list(cells.values())
    names = [c.name for c in out]
    for c in out:
        if names.count(c.name) > 1:
            c.name = f"{c.name}:{c.silicon}:{c.model}"
    return out


# --------------------------------------------------------------------------
# The batch 1 fit and the forms


def fit_floor_rate(rows):
    """Least squares TTFT = F + p * s on batch 1 rows, R = 1000 / s tokens/s.

    Raises InsufficientPromptLengths with fewer than two prompt lengths, since
    one length cannot separate a floor from a rate.
    """
    b1 = [r for r in rows if r["batch"] == 1]
    prompts = {r["avg_prompt_tokens"] for r in b1}
    if len(prompts) < 2:
        raise InsufficientPromptLengths(
            f"batch 1 rows at {len(prompts)} prompt length(s); two are needed "
            f"to separate a floor from a rate")
    xs = [float(r["avg_prompt_tokens"]) for r in b1]
    ys = [float(r["measured_ttft_ms"]) for r in b1]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    floor = my - slope * mx
    # A non-positive slope leaves R not positive and finite; P1 then fails.
    rate = 1000.0 / slope if slope != 0 else float("inf")
    errs = [abs((floor + slope * x) - y) / y for x, y in zip(xs, ys, strict=True)]
    return Fit(floor_ms=floor, rate_tok_s=rate, n_rows=n, n_prompts=len(prompts),
               median_err=statistics.median(errs))


def predict(form, fit, batch, prompt):
    """T_A, T_B or T_1 in ms for one configuration."""
    per_prompt_ms = prompt / fit.rate_tok_s * 1000.0
    if form == "T_A":
        return fit.floor_ms + batch * per_prompt_ms
    if form == "T_B":
        return fit.floor_ms + (batch + 1) / 2.0 * per_prompt_ms
    if form == "T_1":
        return fit.floor_ms + per_prompt_ms
    raise ValueError(form)


def configurations(rows):
    """{(batch, prompt, output): median measured TTFT ms} above batch 1."""
    groups = {}
    for r in rows:
        if r["batch"] <= 1:
            continue
        key = (r["batch"], r["avg_prompt_tokens"], r["avg_output_tokens"])
        groups.setdefault(key, []).append(float(r["measured_ttft_ms"]))
    return {k: statistics.median(v) for k, v in sorted(groups.items())}


def _errors(preds, configs):
    errs = []
    for key, measured in configs.items():
        p = preds.get(key)
        errs.append(float("inf") if p is None else abs(p - measured) / measured)
    if not errs:
        return FormResult(0, None, None)
    return FormResult(len(errs), statistics.median(errs), max(errs))


# --------------------------------------------------------------------------
# The baseline. The only place berth is imported.


def _berth_baseline(cell):
    """(t0_fn, peak_tok_s) for a cell, or (None, None) if berth does not know
    the silicon or the model.

    t0_fn(batch, prompt, output) returns berth.estimate ttft_ms against the
    FLEET priors as committed, with no cell-specific fitting. T_0 is printed
    for reference and enters no pass rule.

    peak_tok_s is the cell's peak prefill rate for P1: datasheet dense peak at
    the weight dtype over the linear prefill cost, 2 x active params FLOPs per
    token, the same definition bench/audit_traces.py uses. It needs the
    silicon and model specs, which live in berth.
    """
    # Run as `python registrations/b16_analyze.py`, the script's own folder
    # leads the path and the checkout root does not; add the root so the
    # berth in this checkout is the one read.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from berth.estimate import estimate, replica_layout
    from berth.silicon import FLEET
    from berth.workload import MODELS, WorkloadSpec, profile

    hw = FLEET.get(cell.silicon)
    model = MODELS.get(cell.model)
    if hw is None or model is None:
        return None, None
    if cell.weight_bytes != model.bytes_per_param:
        model = model.quantized(cell.weight_bytes)

    def t0(batch, prompt, output):
        sig = profile(WorkloadSpec(model=model, avg_prompt_tokens=prompt,
                                   avg_output_tokens=output, target_batch=batch))
        return estimate(sig, hw, hw.base_price_hr).ttft_ms

    b1 = [r for r in cell.rows if r["batch"] == 1] or cell.rows
    longest = max(b1, key=lambda r: r["avg_prompt_tokens"])
    sig = profile(WorkloadSpec(model=model,
                               avg_prompt_tokens=longest["avg_prompt_tokens"],
                               avg_output_tokens=longest["avg_output_tokens"],
                               target_batch=1))
    n_dev, tp_scale = replica_layout(sig, hw)
    peak_flops = n_dev * hw.peak_tflops_for(model.bytes_per_param) * 1e12 * tp_scale
    peak_tok_s = peak_flops / (2.0 * model.active_params_b * 1e9)
    return t0, peak_tok_s


# --------------------------------------------------------------------------
# Residual shape: slope or step in batched tokens


def _sse(vals):
    if not vals:
        return 0.0
    m = sum(vals) / len(vals)
    return sum((v - m) ** 2 for v in vals)


def residual_shape(fit, configs):
    """Classify the excess of measured TTFT over the batch 1 fit, F + p / R.

    Excess E per configuration against x = (b - 1) * p, the extra tokens a
    slope form puts ahead of a request, and N = b * p, the batched tokens a
    cap acts on. A straight line in x (any intercept, any slope) competes with
    a single step in N at the best split. The step wins when its squared
    error is under STEP_SSE_RATIO of the line's.
    """
    if not configs:
        return "no configurations above batch 1"
    pts = []
    for (b, p, _o), measured in configs.items():
        base = fit.floor_ms + p / fit.rate_tok_s * 1000.0
        pts.append(((b - 1) * p, b * p, measured - base, measured))
    if max(abs(e) / m for _x, _n, e, m in pts) <= TOL:
        return f"none: every configuration within {TOL:.0%} of the batch 1 fit"
    xs = [x for x, _n, _e, _m in pts]
    es = [e for _x, _n, e, _m in pts]
    n = len(pts)
    mx, me = sum(xs) / n, sum(es) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    k = sum((x - mx) * (e - me) for x, e in zip(xs, es, strict=True)) / sxx if sxx else 0.0
    a = me - k * mx
    sse_line = sum((e - (a + k * x)) ** 2 for x, e in zip(xs, es, strict=True))

    by_n = sorted(pts, key=lambda t: t[1])
    distinct = sorted({t[1] for t in by_n})
    best = None
    for lo, hi in zip(distinct, distinct[1:], strict=False):
        below = [t[2] for t in by_n if t[1] <= lo]
        above = [t[2] for t in by_n if t[1] >= hi]
        sse = _sse(below) + _sse(above)
        if best is None or sse < best[0]:
            height = sum(above) / len(above) - sum(below) / len(below)
            best = (sse, lo, hi, height)
    if best is not None and best[0] < STEP_SSE_RATIO * sse_line:
        _sse_step, lo, hi, height = best
        return (f"step: between {lo} and {hi} batched tokens, "
                f"height {height:+.0f} ms")
    implied = f", implied rate {1000.0 / k:.0f} tok/s" if k > 0 else ""
    return f"slope: {k * 1000.0:+.3f} ms per 1000 queued tokens{implied}"


# --------------------------------------------------------------------------
# Per cell


def analyze_cell(cell, max_num_seqs=64, baseline=_berth_baseline):
    res = CellResult(cell=cell)
    try:
        fit = fit_floor_rate(cell.rows)
    except InsufficientPromptLengths as e:
        res.refused = str(e)
        return res
    res.fit = fit
    t0, peak = baseline(cell)
    res.peak_tok_s = peak

    # P1
    reasons = []
    if fit.median_err > P1_MEDIAN:
        reasons.append(f"batch 1 median error {fit.median_err:.1%} over {P1_MEDIAN:.0%}")
    if not (fit.rate_tok_s > 0 and math.isfinite(fit.rate_tok_s)):
        reasons.append(f"fitted R {fit.rate_tok_s:.0f} tok/s is not positive and finite")
    elif peak is None:
        reasons.append("peak prefill rate unknown: silicon or model not in berth")
    elif fit.rate_tok_s > peak:
        reasons.append(f"R {fit.rate_tok_s:.0f} tok/s over peak {peak:.0f} tok/s")
    res.p1 = not reasons
    res.p1_reason = "; ".join(reasons)

    if cell.prefix_caching:
        res.excluded = "the run's sidecar records prefix caching as on"

    configs = configurations(cell.rows)
    limit = NEAR_LIMIT_FRACTION * max_num_seqs
    main_cfg = {k: v for k, v in configs.items() if k[0] < limit}
    near_cfg = {k: v for k, v in configs.items() if k[0] >= limit}

    preds = {}
    if res.p1:
        for form in FITTED_FORMS:
            preds[form] = {k: predict(form, fit, k[0], k[1]) for k in configs}
    if t0 is not None:
        preds["T_0"] = {k: t0(*k) for k in configs}
    for form in FORMS:
        if form in preds:
            res.forms[form] = _errors(preds[form], main_cfg)
            res.near_limit[form] = _errors(preds[form], near_cfg)

    if res.p1:
        res.residual = residual_shape(fit, main_cfg)

    read_p2_p4 = res.p1 and not res.excluded
    t1 = res.forms.get("T_1")
    for form in CANDIDATE_FORMS:
        fr = res.forms.get(form)
        if not read_p2_p4 or fr is None or fr.median_err is None:
            continue
        res.p2[form] = fr.median_err <= TOL and fr.worst_err <= WORST_TOL
        res.p3[form] = (t1 is not None and t1.median_err is not None
                        and fr.median_err < t1.median_err)
        res.p4[form] = fr.median_err <= TOL
    return res


# --------------------------------------------------------------------------
# Session verdicts


def _is_p4_cell(cell):
    return cell.model == "llama3-8b" and cell.precision.startswith("bf16")


def summarize(results, label="exploratory"):
    """Session verdicts. A cell is read when it passes P1 and is not excluded.

    P2 and P3: the form passes on every cell read. Under a confirmatory read
    P2 is read only when at least P2_MIN_CELLS cells are read and every cell
    in the directory is read; otherwise P2 and P3 are None, "not read".
    P4: the form's median is within TOL on at least P4_MIN_CELLS bf16
    Llama-3-8B cells read. Returns a dict for tests.
    """
    read = [r for r in results if r.p1 and not r.excluded]
    out = {"cells_read": [r.cell.name for r in read], "p2_not_read": ""}
    if label == "confirmatory":
        if len(read) < P2_MIN_CELLS:
            out["p2_not_read"] = (f"{len(read)} cell(s) pass P1 and are read; "
                                  f"P2 needs {P2_MIN_CELLS}")
        elif len(read) < len(results):
            out["p2_not_read"] = (f"{len(results) - len(read)} cell(s) fail P1 "
                                  f"or are excluded")
    for form in CANDIDATE_FORMS:
        if out["p2_not_read"]:
            p2 = p3 = None
        else:
            p2 = bool(read) and all(r.p2.get(form, False) for r in read)
            p3 = bool(read) and all(r.p3.get(form, False) for r in read)
        p4_cells = [r for r in read if _is_p4_cell(r.cell)]
        p4_count = sum(1 for r in p4_cells if r.p4.get(form, False))
        out[form] = {"P2": p2, "P3": p3, "P4": p4_count >= P4_MIN_CELLS,
                     "P4_count": p4_count, "P4_of": len(p4_cells)}
    passing = [f for f in CANDIDATE_FORMS if out[f]["P2"]]
    out["pass"] = passing[0] if len(passing) == 1 else None
    out["both_pass"] = len(passing) == 2
    return out


# --------------------------------------------------------------------------
# Output


def _pct(v):
    return "n/a" if v is None else ("inf" if v == float("inf") else f"{v:.1%}")


def _pf(v):
    return "-" if v is None else ("PASS" if v else "FAIL")


def _nr(v):
    return "not read" if v is None else _pf(v)


def report(results, summary, label, out=None):
    w = (out or sys.stdout).write
    w(f"B16 batched-prefill term. Read: {label}. Every figure below is {label}.\n")
    w(f"Thresholds: P1 batch 1 median <= {P1_MEDIAN:.0%} and R <= peak; "
      f"P2 median <= {TOL:.0%} and worst <= {WORST_TOL:.0%}; "
      f"P3 median below T_1; P4 median <= {TOL:.0%} on >= {P4_MIN_CELLS} "
      f"bf16 llama3-8b cells. T_0 is printed for reference and enters no "
      f"pass rule.\n\n")
    for r in results:
        c = r.cell
        caching = {True: "on", False: "off", None: "not recorded"}[c.prefix_caching]
        w(f"cell {c.name}  ({c.silicon} / {c.model} / {c.precision}, "
          f"prefix caching {caching})\n")
        if r.refused:
            w(f"  REFUSED: no fit. {r.refused}.\n\n")
            continue
        f = r.fit
        peak = "unknown" if r.peak_tok_s is None else f"{r.peak_tok_s:.0f}"
        w(f"  batch 1 fit: F {f.floor_ms:.1f} ms, R {f.rate_tok_s:.0f} tok/s "
          f"(peak {peak}), {f.n_rows} rows at {f.n_prompts} prompt lengths, "
          f"median error {_pct(f.median_err)}  P1 {_pf(r.p1)}\n")
        if not r.p1:
            w(f"  P1 fails: {r.p1_reason}. Cell excluded from P2 to P4.\n")
        if r.excluded:
            w(f"  EXCLUDED: {r.excluded}.\n")
        w(f"  {'form':<5}{'configs':>8}{'median':>9}{'worst':>9}"
          f"{'P2':>6}{'P3':>6}{'P4':>6}\n")
        for form in FORMS:
            fr = r.forms.get(form)
            if fr is None:
                why = ("not predicted: P1 failed" if form != "T_0"
                       else "not predicted: silicon or model not in berth")
                w(f"  {form:<5}  {why}\n")
                continue
            p2, p3, p4 = (_pf(r.p2.get(form)), _pf(r.p3.get(form)),
                          _pf(r.p4.get(form)))
            if summary["p2_not_read"] and form in CANDIDATE_FORMS:
                p2 = p3 = "n/r"   # P2 is not scored on one cell
            w(f"  {form:<5}{fr.n_configs:>8}{_pct(fr.median_err):>9}"
              f"{_pct(fr.worst_err):>9}{p2:>6}{p3:>6}{p4:>6}\n")
        near = [(k, v) for k, v in r.near_limit.items() if v.n_configs]
        for form, fr in near:
            w(f"  at or near the sequence limit, {form}: {fr.n_configs} configs, "
              f"median {_pct(fr.median_err)}, worst {_pct(fr.worst_err)}\n")
        if r.residual:
            w(f"  residual over the batch 1 fit: {r.residual}\n")
        w("\n")

    w(f"Session ({label}), cells read: {len(summary['cells_read'])}\n")
    if summary["p2_not_read"]:
        w(f"  P2 not read: {summary['p2_not_read']}. P3 not read.\n")
    for form in CANDIDATE_FORMS:
        s = summary[form]
        w(f"  {form}: P2 {_nr(s['P2'])}  P3 {_nr(s['P3'])}  "
          f"P4 {_pf(s['P4'])} ({s['P4_count']} of {s['P4_of']} bf16 llama3-8b cells)\n")
    if summary["p2_not_read"]:
        w("  pass: none named. P2 not read.\n")
    elif summary["pass"]:
        w(f"  pass: {summary['pass']}\n")
    elif summary["both_pass"]:
        w("  pass: none named. T_A and T_B both pass P2; the data does not "
          "separate them.\n")
    else:
        w("  pass: none. Neither form passes P2.\n")


def main(argv=None):
    p = argparse.ArgumentParser(prog="b16_analyze", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("data_dir", help="directory of *.jsonl trace files, one cell each")
    p.add_argument("--read", default="exploratory",
                   choices=["exploratory", "confirmatory", "synthetic"],
                   help="label printed on every figure")
    p.add_argument("--max-num-seqs", type=int, default=64,
                   help="server sequence limit; 64 on the replication path")
    args = p.parse_args(argv)
    cells = load_cells(args.data_dir)
    if not cells:
        print(f"no *.jsonl cells in {args.data_dir}", file=sys.stderr)
        return 2
    results = [analyze_cell(c, args.max_num_seqs) for c in cells]
    report(results, summarize(results, args.read), args.read)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
