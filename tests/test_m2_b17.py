"""B17 per-record fields (Phase 5) and the drift estimator (B17_DRIFT)."""

import json
import math
import random
import statistics
from pathlib import Path

import pytest

from bench import drift as dr
from bench import repeatability as rp
from bench.sounding import load_jsonl

ROOT = Path(__file__).resolve().parent.parent
MEASURED = sorted((ROOT / "data" / "measured").glob("*.jsonl"))


def _reps(values_ms):
    return [{"ttft_ms": 100.0, "tpot_ms": v} for v in values_ms]


def _rec(tpots, floor=0.05, quality=None, ident="detected"):
    q = quality or {"state": "evaluated", "meets_floor": True}
    return rp.build_record({"batch": 8, "prompt": 512, "output": 128}, _reps(tpots),
                           price_hr=2.0, price_basis="test", drift={"tau_ucl": 0.02,
                                                                    "floor": floor},
                           quality=q, identity_level=ident, model_revision="r" * 40)


# ------------------------------------------------------------ record fields

def test_exit_existing_cells_carry_spread_interval_flags():
    assert len(MEASURED) == 7
    for path in MEASURED:
        groups = rp.group_traces(load_jsonl(str(path)))
        for (b, p, o), reps in groups.items():
            r = rp.build_record({"batch": b, "prompt": p, "output": o}, reps, price_hr=1.0,
                                price_basis="t", drift=None, quality=None,
                                identity_level="not_detected", model_revision=None)
            for k in ("median", "spread_rel", "half_width", "interval_low",
                      "interval_high", "interval_basis", "flags", "floor", "threshold",
                      "rule_version", "tau", "model_revision"):
                assert k in r, (path.name, k)
            assert r["interval_low"] <= r["median"] <= r["interval_high"]
            assert r["interval_basis"] == "floor_only" and "too_few_repetitions" in r["flags"]
            assert r["ranked"] is False


def test_exit_planted_50pct_spread_flagged_20pct_not():
    base = [10.0] * 10
    r50 = _rec(base[:8] + [8.0, 13.0])     # (13 - 8) / 10 = 50%
    r20 = _rec(base[:8] + [9.0, 11.0])     # 20%
    assert r50["spread_rel"] == pytest.approx(0.5) and "unstable" in r50["flags"]
    assert r20["spread_rel"] == pytest.approx(0.2) and "unstable" not in r20["flags"]
    assert r20["flags"] == [] and r20["ranked"]


def test_falsification_two_reps_use_floor_alone():
    r = _rec([10.0, 10.4])
    assert r["interval_basis"] == "floor_only" and r["half_width"] == 0.05 and r["se"] is None
    assert "too_few_repetitions" in r["flags"]


def test_falsification_ten_reps_narrower_than_five_when_se_dominates():
    rng = random.Random(3)
    wins = 0
    trials = 0
    for _ in range(200):
        vals = [10 * math.exp(rng.gauss(0, 0.12)) for _ in range(10)]
        r5, r10 = _rec(vals[:5], floor=0.025), _rec(vals, floor=0.025)
        if r5["interval_basis"] == "se" and r10["interval_basis"] == "se":
            trials += 1
            wins += r10["half_width"] < r5["half_width"]
    # The registered claim is about the rule, so check it on equal spread too.
    same = [9.0, 9.5, 10.0, 10.5, 11.0]
    five, ten = _rec(same, floor=0.0), _rec(same + same, floor=0.0)
    assert ten["spread_rel"] == five["spread_rel"] and ten["half_width"] < five["half_width"]
    assert trials > 50 and wins / trials > 0.6


def test_falsification_ttft_changes_no_rank():
    a = rp.build_record({"batch": 8, "prompt": 512, "output": 128},
                        [{"ttft_ms": 50.0, "tpot_ms": 10.0}] * 6, price_hr=2.0,
                        price_basis="t", drift=None, quality=None,
                        identity_level="detected", model_revision=None)
    b = rp.build_record({"batch": 8, "prompt": 512, "output": 128},
                        [{"ttft_ms": 5000.0, "tpot_ms": 10.0}] * 6, price_hr=2.0,
                        price_basis="t", drift=None, quality=None,
                        identity_level="detected", model_revision=None)
    for k in ("median", "interval_low", "interval_high", "flags"):
        assert a[k] == b[k]


def test_flags_for_quality_identity_and_drift():
    assert "below_quality_floor" in _rec([10.0] * 10,
                                         quality={"state": "evaluated",
                                                  "meets_floor": False})["flags"]
    assert "identity_not_detected" in _rec([10.0] * 10, ident="not_detected")["flags"]
    assert "family_floor_above_25pct" in _rec([10.0] * 10, floor=0.3)["flags"]
    r = rp.build_record({"batch": 1, "prompt": 1, "output": 2}, _reps([10.0] * 10),
                        price_hr=1, price_basis="t", drift=None,
                        quality={"state": "evaluated", "meets_floor": True},
                        identity_level="detected", model_revision="x")
    assert r["flags"] == ["drift_not_measured"] and r["tau"] is None


def test_cost_is_decode_rate():
    # batch 8 at 10 ms/token: 2,880,000 tokens/hr; $2.88/hr -> $1.00 per Mtok
    assert rp.cost_per_mtok(2.88, 8, 10.0) == pytest.approx(1.0)


# ------------------------------------------------------------- chi-square

@pytest.mark.parametrize("df,ref", [(3, 0.3518), (6, 1.6354), (12, 5.2260)])
def test_chi2_quantile_matches_table(df, ref):
    assert round(dr.chi2_quantile(0.05, df), 4) == ref


def test_chi2_upper_tail_known_value():
    assert dr.chi2_quantile(0.95, 6) == pytest.approx(12.5916, abs=1e-4)


# ---------------------------------------------------------- coverage

def _family_run(rng, tau, noise, cells, sessions, n=10):
    x, se = [], []
    for _ in range(cells):
        mu = rng.gauss(0, 0.5)
        rx, rs = [], []
        for _ in range(sessions):
            m = mu + rng.gauss(0, tau)
            reps = [math.exp(m + rng.gauss(0, noise)) for _ in range(n)]
            rx.append(math.log(statistics.median(reps)))
            rs.append(dr.session_se(rp.spread_rel(reps), n))
        x.append(rx)
        se.append(rs)
    return dr.tau_ucl(x, se)


@pytest.mark.parametrize("cells,sessions", [(3, 3), (1, 4)])
@pytest.mark.parametrize("noise", [0.03, 0.06])
@pytest.mark.parametrize("tau", [0.0, 0.02, 0.04, 0.08])
def test_planted_tau_coverage_880_of_1000(cells, sessions, noise, tau):
    rng = random.Random(hash((cells, sessions, noise, tau)) & 0xFFFFFFFF)
    hits = 0
    for _ in range(1000):
        r = _family_run(rng, tau, noise, cells, sessions)
        assert r["floor"] == pytest.approx(0.025 + 1.25 * r["tau_ucl"])
        hits += r["tau_ucl"] >= tau
    assert hits >= 880, hits


def test_floor_line_and_unranked_threshold():
    assert rp.floor_from_tau(0.02) == pytest.approx(0.05)
    assert rp.floor_from_tau(0.04) == pytest.approx(0.075)
    assert rp.floor_from_tau(0.06) == pytest.approx(0.10)
    assert rp.floor_from_tau(0.18) == pytest.approx(0.25)


# ------------------------------------------------------- reading sessions

COND = {"model_revision": "315b" + "0" * 36, "serving_stack_version": "vllm==1",
        "launch_command": "serve", "silicon": "l40s"}


def _write_session(root, cell, sid, date, configs, cond=COND, node="n1"):
    d = root / cell / sid
    d.mkdir(parents=True)
    meta = {"session_id": sid, "date": date, "node_id": node,
            "conditions": {**cond, "session_id": sid, "date": date, "node_id": node}}
    (d / "session.json").write_text(json.dumps(meta))
    lines = [json.dumps({"batch": b, "prompt": 512, "output": 128, "median": m,
                         "spread_rel": 0.05, "n_reps": 10}) for b, m in configs]
    (d / "records.jsonl").write_text("\n".join(lines) + "\n")


def test_pairing_excludes_partial_configuration_never_imputes(tmp_path):
    cell = "l40s_llama3-8b"
    _write_session(tmp_path, cell, "s1", "2026-12-18", [(1, 10.0), (8, 2.0)])
    _write_session(tmp_path, cell, "s2", "2026-12-19", [(1, 10.2), (8, 2.1)])
    _write_session(tmp_path, cell, "s3", "2026-12-20", [(1, 9.9)])
    r = dr.analyze_cell(cell, dr.load_sessions(tmp_path, cell), COND)
    assert r["excluded_configurations"] == ["b8_p512_o128"]
    assert r["paired_configurations"] == 1 and len(r["x"]) == 3
    assert r["x"][0] == pytest.approx(math.log(10.0))


def test_nov8_style_session_without_revision_is_excluded(tmp_path):
    cell = "l40s_llama3-8b"
    nov = {k: v for k, v in COND.items() if k != "model_revision"}
    _write_session(tmp_path, cell, "nov08", "2026-11-08", [(1, 10.0)], cond=nov)
    _write_session(tmp_path, cell, "s1", "2026-12-18", [(1, 10.0)])
    r = dr.analyze_cell(cell, dr.load_sessions(tmp_path, cell), COND)
    assert [e["session"] for e in r["excluded_sessions"]] == ["nov08"]
    assert "no model_revision" in r["excluded_sessions"][0]["reason"]


def test_changed_condition_invalidates_session_and_outlier_is_listed(tmp_path):
    cell = "l40s_llama3-8b"
    _write_session(tmp_path, cell, "s1", "2026-12-18", [(1, 10.0)])
    _write_session(tmp_path, cell, "s2", "2026-12-19", [(1, 10.0)])
    _write_session(tmp_path, cell, "s3", "2026-12-20", [(1, 14.0)])
    _write_session(tmp_path, cell, "s4", "2026-12-21", [(1, 10.0)],
                   cond={**COND, "serving_stack_version": "vllm==2"})
    _write_session(tmp_path, cell, "s5", "2026-12-22", [(1, 10.0)])
    r = dr.analyze_cell(cell, dr.load_sessions(tmp_path, cell), COND)
    assert r["excluded_sessions"][0]["session"] == "s4"
    assert "serving_stack_version" in r["excluded_sessions"][0]["reason"]
    assert [o["session"] for o in r["outliers_over_25pct"]] == ["s3"]


def test_without_registered_conditions_first_session_is_the_reference(tmp_path):
    cell = "l40s_llama3-8b"
    _write_session(tmp_path, cell, "s1", "2026-12-18", [(1, 10.0)])
    _write_session(tmp_path, cell, "s2", "2026-12-19", [(1, 10.0)],
                   cond={**COND, "launch_command": "serve --max-num-seqs 8"})
    r = dr.analyze_cell(cell, dr.load_sessions(tmp_path, cell), None)
    assert [e["session"] for e in r["excluded_sessions"]] == ["s2"]


def test_family_without_sessions_is_drift_not_measured(tmp_path):
    r = dr.analyze_family("amd", tmp_path)
    assert r["status"] == "drift not measured"


def test_family_end_to_end_writes_tau_and_floor(tmp_path):
    for i, cell in enumerate(dr.FAMILIES["nvidia"]):
        for s, m in enumerate((10.0, 10.3, 9.8)):
            _write_session(tmp_path, cell, f"s{s}", f"2026-12-{18 + s}", [(1, m * (i + 1))])
    out = tmp_path / "out"
    dr.main(["--root", str(tmp_path), "--family", "nvidia", "--out", str(out)])
    res = json.loads((out / "nvidia.json").read_text())
    assert res["df"] == 6 and res["status"] == "measured"
    assert res["floor"] == pytest.approx(0.025 + 1.25 * res["tau_ucl"])
    assert (out / "nvidia.md").read_text().startswith("# B17 drift: nvidia")


def test_drift_and_repeatability_import_nothing_from_berth():
    for f in ("drift.py", "repeatability.py", "evaluate.py"):
        assert "berth" not in _imports(ROOT / "bench" / f)


def _imports(path):
    import ast
    mods = set()
    for node in ast.walk(ast.parse(Path(path).read_text())):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods
