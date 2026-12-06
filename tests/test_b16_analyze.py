"""Tests for registrations/b16_analyze.py on synthetic traces.

Every trace here is generated with a planted floor F and rate R. None is a
measurement. The script is not run on data/measured in these tests.
"""

import importlib.util
import io
import json
import math
import pathlib
import random

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "b16_analyze", ROOT / "registrations" / "b16_analyze.py")
b16 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b16)

F_MS = 60.0
R_TOK_S = 25000.0
PROMPTS = (512, 2048, 7680)
BATCHES = (1, 2, 3, 4, 6, 8, 12, 16, 32)
REPS = 4
NOISE = 0.01
CAP_TOKENS = 16384
STEP_MS = 600.0


def _truth(form, b, p):
    per = p / R_TOK_S * 1000.0
    if form == "T_A":
        return F_MS + b * per
    if form == "T_B":
        return F_MS + (b + 1) / 2.0 * per
    if form == "T_1":
        # No batch term: first-token time is the batch 1 time at every batch.
        return F_MS + per
    if form == "cap":
        # A batched-token cap: first-token time does not slope with the batch.
        # It holds at the batch 1 value until b * p crosses the cap, then steps.
        return F_MS + per + (STEP_MS if b * p > CAP_TOKENS else 0.0)
    raise ValueError(form)


def _write_cell(tmp_path, form, name="synthetic", prompts=PROMPTS,
                batches=BATCHES, silicon="h100-sxm", model="llama3-8b",
                seed=0, meta=None):
    rng = random.Random(seed)
    lines = []
    for b in batches:
        for p in prompts:
            for _ in range(REPS):
                t = _truth(form, b, p) * (1.0 + rng.uniform(-NOISE, NOISE))
                lines.append(json.dumps({
                    "schema": 5, "silicon": silicon, "model_name": model,
                    "batch": b, "avg_prompt_tokens": p, "avg_output_tokens": 128,
                    "measured_ttft_ms": t, "measured_tpot_ms": 10.0,
                    "source": "mock", "silicon_provenance": "captured",
                }))
    path = tmp_path / f"{name}.jsonl"
    path.write_text("\n".join(lines) + "\n")
    if meta is not None:
        (tmp_path / f"{name}.jsonl.meta.json").write_text(json.dumps(meta))
    return path


def _run(tmp_path, label="synthetic", **kw):
    cells = b16.load_cells(str(tmp_path))
    results = [b16.analyze_cell(c, **kw) for c in cells]
    return results, b16.summarize(results, label)


def test_tol_matches_bench_validate():
    from bench.validate import TOL
    assert b16.TOL == TOL
    assert b16.WORST_TOL == 2 * TOL


@pytest.mark.parametrize("form", ["T_A", "T_B", "T_1"])
def test_recovers_planted_floor_and_rate(tmp_path, form):
    _write_cell(tmp_path, form)
    (res,), _ = _run(tmp_path)
    assert abs(res.fit.floor_ms - F_MS) / F_MS <= 0.02
    assert abs(res.fit.rate_tok_s - R_TOK_S) / R_TOK_S <= 0.02
    assert res.p1
    # T_A, T_B and T_1 are all predicted from the cell's one F and one R.
    assert {"T_A", "T_B", "T_1", "T_0"} <= set(res.forms)
    # The planted form is recovered: its error is at the noise level.
    assert res.forms[form].median_err <= 2 * NOISE
    assert res.forms[form].worst_err <= 3 * NOISE


def test_no_batch_term_fails_p3(tmp_path):
    _write_cell(tmp_path, "T_1")
    (res,), summary = _run(tmp_path)
    assert res.p1
    assert res.forms["T_1"].median_err <= 2 * NOISE
    assert not res.p3["T_A"] and not res.p3["T_B"]
    assert not summary["T_A"]["P3"] and not summary["T_B"]["P3"]
    assert summary["pass"] is None


@pytest.mark.parametrize("form,other", [("T_A", "T_B"), ("T_B", "T_A")])
def test_names_planted_form_as_the_pass(tmp_path, form, other):
    _write_cell(tmp_path, form)
    (res,), summary = _run(tmp_path)
    assert res.p2[form] and not res.p2[other]
    assert summary["pass"] == form
    assert summary[form]["P2"] and not summary[other]["P2"]
    # T_1 is the same fit with no batch term, so the planted form beats it.
    assert res.p3[form]
    # T_0 enters no pass rule: a T_0 that beats every form changes nothing.
    (cell,) = b16.load_cells(str(tmp_path))
    measured = b16.configurations(cell.rows)
    t0_best = b16.analyze_cell(
        cell, baseline=lambda c: (lambda b, p, o: measured[(b, p, o)], 1e9))
    assert t0_best.forms["T_0"].median_err == 0.0
    assert t0_best.forms[form].median_err > 0.0
    assert t0_best.p2 == res.p2 and t0_best.p3 == res.p3
    assert res.residual.startswith("slope")


def test_cap_fails_both_forms_and_reports_a_step(tmp_path):
    _write_cell(tmp_path, "cap")
    (res,), summary = _run(tmp_path)
    assert res.p1, res.p1_reason  # batch 1 is clean: every prompt is under the cap
    assert abs(res.fit.rate_tok_s - R_TOK_S) / R_TOK_S <= 0.02
    assert not res.p2["T_A"] and not res.p2["T_B"]
    assert summary["pass"] is None and not summary["both_pass"]
    assert res.residual.startswith("step")
    # The step sits at the cap and has the planted height.
    lo, hi = (int(s) for s in res.residual.split("between ")[1]
              .split(" batched")[0].split(" and "))
    assert lo <= CAP_TOKENS < hi
    height = float(res.residual.split("height ")[1].split(" ms")[0])
    assert abs(height - STEP_MS) / STEP_MS <= 0.10


def test_refuses_cell_with_one_prompt_length_at_batch_1(tmp_path):
    rng = random.Random(1)
    lines = []
    for b, p in [(1, 2048)] * 4 + [(4, 2048), (4, 512), (8, 7680)]:
        lines.append(json.dumps({
            "schema": 5, "silicon": "h100-sxm", "model_name": "llama3-8b",
            "batch": b, "avg_prompt_tokens": p, "avg_output_tokens": 128,
            "measured_ttft_ms": _truth("T_A", b, p) * (1 + rng.uniform(-0.01, 0.01)),
            "measured_tpot_ms": 10.0}))
    (tmp_path / "one.jsonl").write_text("\n".join(lines) + "\n")
    with pytest.raises(b16.InsufficientPromptLengths):
        b16.fit_floor_rate([json.loads(x) for x in lines])
    (res,), summary = _run(tmp_path)
    assert res.refused and res.fit is None and not res.p1
    assert summary["cells_read"] == []
    out = io.StringIO()
    b16.report([res], summary, "synthetic", out=out)
    assert "REFUSED: no fit" in out.getvalue()
    assert "1 prompt length(s)" in out.getvalue()


def test_p1_fails_when_rate_exceeds_peak(tmp_path):
    _write_cell(tmp_path, "T_A")
    cells = b16.load_cells(str(tmp_path))
    res = b16.analyze_cell(cells[0], baseline=lambda c: (None, R_TOK_S / 2))
    assert not res.p1 and "over peak" in res.p1_reason
    assert res.p2 == {} and "T_A" not in res.forms


def test_unknown_silicon_has_no_baseline_and_fails_p1(tmp_path):
    _write_cell(tmp_path, "T_A", silicon="not-a-card")
    (res,), _ = _run(tmp_path)
    assert res.peak_tok_s is None and not res.p1
    assert "T_0" not in res.forms


def test_caching_on_is_read_and_labeled(tmp_path):
    _write_cell(tmp_path, "T_A", meta={"prefix_caching": True})
    (res,), summary = _run(tmp_path)
    assert res.cell.prefix_caching is True
    assert res.p1 and res.p2["T_A"]
    assert summary["cells_read"] == ["synthetic"] and summary["pass"] == "T_A"
    out = io.StringIO()
    b16.report([res], summary, "synthetic", out=out)
    assert "prefix caching: on" in out.getvalue()


def test_no_sidecar_prints_not_recorded(tmp_path):
    _write_cell(tmp_path, "T_A")
    (res,), summary = _run(tmp_path)
    out = io.StringIO()
    b16.report([res], summary, "synthetic", out=out)
    assert "prefix caching: not recorded" in out.getvalue()


def test_cache_inflated_rate_above_peak_fails_p1(tmp_path):
    # A cache serving the prompt makes batch 1 time nearly flat in p, so the
    # fitted R lands far above the card's peak. P1 is the guard; nothing else.
    peak = 989e12 / 16e9                        # h100-sxm bf16, llama3-8b
    rng = random.Random(3)
    lines = []
    for p in PROMPTS:
        for _ in range(REPS):
            t = (F_MS + p / (20 * peak) * 1000.0) * (1 + rng.uniform(-NOISE, NOISE))
            lines.append(json.dumps({
                "schema": 5, "silicon": "h100-sxm", "model_name": "llama3-8b",
                "batch": 1, "avg_prompt_tokens": p, "avg_output_tokens": 128,
                "measured_ttft_ms": t, "measured_tpot_ms": 10.0}))
    (tmp_path / "cached.jsonl").write_text("\n".join(lines) + "\n")
    (tmp_path / "cached.jsonl.meta.json").write_text(json.dumps({"prefix_caching": True}))
    (res,), summary = _run(tmp_path)
    assert math.isclose(res.peak_tok_s, peak)
    assert res.fit.rate_tok_s > peak
    assert not res.p1 and "over peak" in res.p1_reason
    assert summary["cells_read"] == []


def test_batches_near_sequence_limit_reported_apart(tmp_path):
    _write_cell(tmp_path, "T_A", batches=(1, 4, 8, 60, 64))
    (res,), _ = _run(tmp_path, max_num_seqs=64)
    assert res.forms["T_A"].n_configs == 2 * len(PROMPTS)
    assert res.near_limit["T_A"].n_configs == 2 * len(PROMPTS)
    out = io.StringIO()
    b16.report([res], b16.summarize([res]), "synthetic", out=out)
    assert "at or near the sequence limit" in out.getvalue()


def test_p1_requires_positive_rate(tmp_path):
    rows = [{"batch": 1, "avg_prompt_tokens": p, "avg_output_tokens": 128,
             "measured_ttft_ms": 500.0 - p / 100.0, "silicon": "h100-sxm",
             "model_name": "llama3-8b"} for p in PROMPTS for _ in range(REPS)]
    cell = b16.Cell("neg", "h100-sxm", "llama3-8b", "bf16", 2.0, None, rows)
    res = b16.analyze_cell(cell)
    assert res.fit.rate_tok_s < 0
    assert not res.p1 and "not positive and finite" in res.p1_reason


def test_confirmatory_p2_not_read_with_one_cell(tmp_path, capsys):
    _write_cell(tmp_path, "T_A")
    (res,), summary = _run(tmp_path, label="confirmatory")
    assert res.p1 and res.forms["T_A"].median_err <= 2 * NOISE  # errors still printed
    assert summary["p2_not_read"]
    assert summary["T_A"]["P2"] is None and summary["T_A"]["P3"] is None
    assert summary["pass"] is None
    assert b16.main([str(tmp_path), "--read", "confirmatory"]) == 0
    out = capsys.readouterr().out
    assert "P2 not read" in out and "T_A: P2 not read" in out
    assert "pass: T_A" not in out
    t_a_row = next(line for line in out.splitlines() if line.strip().startswith("T_A  "))
    assert t_a_row.split()[-3:-1] == ["n/r", "n/r"]  # P2 and P3 columns


def test_confirmatory_p2_read_on_two_cells(tmp_path):
    _write_cell(tmp_path, "T_A", name="sweep1", seed=1)
    _write_cell(tmp_path, "T_A", name="sweep2", seed=2)
    _, summary = _run(tmp_path, label="confirmatory")
    assert not summary["p2_not_read"]
    assert summary["T_A"]["P2"] and summary["T_A"]["P3"]
    assert summary["pass"] == "T_A"


def test_confirmatory_p2_not_read_when_a_sweep_fails_p1(tmp_path):
    _write_cell(tmp_path, "T_A", name="sweep1", seed=1)
    _write_cell(tmp_path, "T_A", name="sweep2", seed=2)
    _write_cell(tmp_path, "T_A", name="sweep3", silicon="not-a-card")
    _, summary = _run(tmp_path, label="confirmatory")
    assert len(summary["cells_read"]) == 2
    assert summary["p2_not_read"] and summary["T_A"]["P2"] is None


def test_constants_fixed_by_the_registration():
    assert b16.NEAR_LIMIT_FRACTION == 0.9
    assert b16.STEP_SSE_RATIO == 0.25
    assert b16.P1_MEDIAN == 0.05
    assert b16.P4_MIN_CELLS == 4
    assert b16.P2_MIN_CELLS == 2


def test_p4_counts_bf16_llama_cells(tmp_path):
    for i in range(4):
        _write_cell(tmp_path, "T_B", name=f"cell{i}", seed=i)
    _, summary = _run(tmp_path)
    assert summary["T_B"]["P4"] and summary["T_B"]["P4_count"] == 4
    assert not summary["T_A"]["P4"]


def test_fp8_from_manifest_and_t0_is_flat_in_batch(tmp_path):
    _write_cell(tmp_path, "T_A", name="h100-sxm_llama3-8b_fp8")
    (tmp_path / "manifest.json").write_text(json.dumps(
        [{"file": "data/x/h100-sxm_llama3-8b_fp8.jsonl", "precision": ["fp8"]}]))
    (cell,) = b16.load_cells(str(tmp_path))
    assert cell.precision == "fp8" and cell.weight_bytes == 1.0
    t0, peak = b16._berth_baseline(cell)
    assert math.isclose(peak, 1979e12 / 16e9)
    assert math.isclose(t0(2, 2048, 128), t0(16, 2048, 128))


def test_main_reads_directory(tmp_path, capsys):
    _write_cell(tmp_path, "T_A")
    assert b16.main([str(tmp_path), "--read", "synthetic"]) == 0
    out = capsys.readouterr().out
    assert "Read: synthetic" in out and "pass: T_A" in out
    assert "\u2014" not in out


def test_runs_as_a_script_from_any_directory(tmp_path):
    import subprocess
    import sys
    _write_cell(tmp_path, "T_A")
    out = subprocess.run(
        [sys.executable, str(ROOT / "registrations" / "b16_analyze.py"),
         str(tmp_path), "--read", "synthetic"],
        cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert "pass: T_A" in out


def test_main_empty_directory(tmp_path):
    assert b16.main([str(tmp_path)]) == 2


def test_b1_grid_two_files_two_cells(tmp_path):
    """B1's grid: batch 1, 2, 3, 4, 6, 8, 12, 16, 32; prompts 512, 2048,
    7680; outputs 128, 256; three repetitions; two files. Each file is one
    cell, the fit uses batch 1 only, and every batch above 1 is scored."""
    batches = (1, 2, 3, 4, 6, 8, 12, 16, 32)
    prompts = (512, 2048, 7680)
    outputs = (128, 256)
    reps = 3
    rng = random.Random(7)
    for name in ("D1", "D2"):
        lines = []
        for b in batches:
            for p in prompts:
                for o in outputs:
                    for _ in range(reps):
                        t = _truth("T_B", b, p) * (1 + rng.uniform(-NOISE, NOISE))
                        lines.append(json.dumps({
                            "schema": 5, "silicon": "h100-sxm",
                            "model_name": "llama3-8b", "batch": b,
                            "avg_prompt_tokens": p, "avg_output_tokens": o,
                            "measured_ttft_ms": t, "measured_tpot_ms": 10.0}))
        (tmp_path / f"{name}.jsonl").write_text("\n".join(lines) + "\n")

    cells = b16.load_cells(str(tmp_path))
    assert [c.name for c in cells] == ["D1", "D2"]
    for c in cells:
        assert len(c.rows) == len(batches) * len(prompts) * len(outputs) * reps

    # The fit sees batch 1 rows only: corrupting every row above batch 1
    # leaves F and R unchanged.
    fit = b16.fit_floor_rate(cells[0].rows)
    poisoned = [dict(r, measured_ttft_ms=1e9) if r["batch"] > 1 else r
                for r in cells[0].rows]
    assert b16.fit_floor_rate(poisoned) == fit
    assert fit.n_rows == len(prompts) * len(outputs) * reps
    assert fit.n_prompts == len(prompts)

    results = [b16.analyze_cell(c) for c in cells]
    summary = b16.summarize(results, "confirmatory")
    scored = (len(batches) - 1) * len(prompts) * len(outputs)
    for r in results:
        assert r.p1
        configs = b16.configurations(r.cell.rows)
        assert {k[0] for k in configs} == set(batches) - {1}
        for form in b16.FORMS:
            assert r.forms[form].n_configs == scored          # every batch above 1
            assert r.near_limit[form].n_configs == 0         # 32 < 0.9 x 64
    assert summary["cells_read"] == ["D1", "D2"] and not summary["p2_not_read"]
    assert summary["pass"] == "T_B" and summary["T_B"]["P3"]
