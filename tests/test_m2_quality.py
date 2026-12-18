"""B11a evaluator and B14 scorer (M2 Phases 3 and 4)."""

import json
import random
import shutil
from pathlib import Path

import pytest

from bench import evaluate as ev
from bench import quality as q

# ------------------------------------------------------------ B11a contract


def test_contract_shape_and_determinism():
    a = ev.evaluate("b14_mmlu", {"answer": 2}, " C")
    assert set(a) == {"answer_normalized", "correct", "grader", "reason"}
    assert a == ev.evaluate("b14_mmlu", {"answer": 2}, " C")
    assert a["correct"] and a["answer_normalized"] == "C"
    assert a["grader"] == "choice_letter:mmlu_letter_v1@1.0.0"


@pytest.mark.parametrize("raw,ok,reason", [
    ("C", True, "match"), (" c", True, "match"), ("(C)", True, "match"), ("C.", True, "match"),
    ("B", False, "mismatch"), ("E", False, "unparseable"), ("", False, "unparseable"),
    ("The answer", False, "unparseable"),
])
def test_mmlu_letter_rules(raw, ok, reason):
    r = ev.evaluate("b14_mmlu", {"answer": "C"}, raw)
    assert (r["correct"], r["reason"]) == (ok, reason)


def test_a_suite_is_data_not_code():
    """A second suite runs through the same contract from suites.json alone."""
    r = ev.evaluate("fixture_exact", {"answer": "Paris"}, "  paris \n")
    assert r["correct"] and r["grader"].startswith("exact_text:")
    with pytest.raises(KeyError):
        ev.evaluate("no_such_suite", {"answer": "x"}, "x")


def test_falsification_rule_change_moves_hash_and_flips_item(tmp_path):
    rules = tmp_path / "rules"
    shutil.copytree(ev.RULES_DIR, rules)
    before = ev.rules_manifest(["b14_mmlu"], rules)
    assert ev.evaluate("b14_mmlu", {"answer": "C"}, "(C)", rules)["correct"]
    doc = json.loads((rules / "mmlu_letter_v1.json").read_text())
    doc["strip_prefix"] = []
    (rules / "mmlu_letter_v1.json").write_text(json.dumps(doc))
    after = ev.rules_manifest(["b14_mmlu"], rules)
    assert before["suites"]["b14_mmlu"]["sha256"] != after["suites"]["b14_mmlu"]["sha256"]
    r = ev.evaluate("b14_mmlu", {"answer": "C"}, "(C)", rules)
    assert not r["correct"] and r["reason"] == "unparseable"


def test_evaluator_imports_nothing_from_berth():
    for f in ("evaluate.py", "quality.py"):
        assert "berth" not in _imports(ev.RULES_DIR.parent / f)


def test_mmlu_export_without_its_packages_says_what_to_install(monkeypatch, tmp_path):
    import sys

    from bench import mmlu_export
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    with pytest.raises(SystemExit, match="huggingface_hub pyarrow"):
        mmlu_export.export(tmp_path)


# ------------------------------------------------------------- B14 task set

def test_registered_items_and_ids():
    items = q.load_items()
    assert len(items["main"]) == 3000 and len(items["pilot"]) == 200
    assert len(set(items["main"]) | set(items["pilot"])) == 3200
    assert items["source"]["revision"] == q.DATASET["revision"]
    assert q.item_id("Q?", ["a", "b", "c", "d"]) == q.item_id("Q?", ("a", "b", "c", "d"))


def test_prompt_is_five_shot_with_letter_answers():
    shots = [{"subject": "x_y", "question": f"s{i}", "choices": ["1", "2", "3", "4"],
              "answer": i % 4} for i in range(5)]
    row = {"subject": "x_y", "question": "target", "choices": ["w", "x", "y", "z"], "answer": 1}
    p = q.build_prompt(row, shots)
    assert p.startswith("The following are multiple choice questions (with answers) about x y.")
    assert p.count("Answer: ") == 5 and p.endswith("target\nA. w\nB. x\nC. y\nD. z\nAnswer:")


@pytest.mark.parametrize("flip,n", [(0.0, 2000), (0.10, 2000), (0.1001, 3000),
                                    (0.15, 3000), (0.1501, None)])
def test_registered_sizing(flip, n):
    assert q.item_count_for_flip_rate(flip) == n


# --------------------------------------------------------- B14 decision rule

def _sim(rng, n, acc, drop, flip):
    """Reference and deployment outcomes with a planted drop and discordance."""
    b_rate, c_rate = (flip + drop) / 2, (flip - drop) / 2
    ref, dep = {}, {}
    for i in range(n):
        u = rng.random()
        if u < b_rate:
            ref[i], dep[i] = True, False
        elif u < b_rate + c_rate:
            ref[i], dep[i] = False, True
        else:
            same = rng.random() < acc
            ref[i] = dep[i] = same
    return ref, dep


def test_exit_identical_endpoints_0_of_20_flagged():
    rng = random.Random(20261216)
    flagged = sum(not q.paired_drop(*_sim(rng, 2000, 0.666, 0.0, 0.10))["meets_floor"]
                  for _ in range(20))
    assert flagged == 0


def test_exit_registered_swap_20_of_20_flagged():
    rng = random.Random(20261217)
    flagged = sum(not q.paired_drop(*_sim(rng, 2000, 0.6, 0.17, 0.30))["meets_floor"]
                  for _ in range(20))
    assert flagged >= 19


def test_falsification_smallest_detected_drop_and_a_smaller_one_passes():
    d = q.detectable_drops(2000, 0.10)
    assert 0.015 < d["flag_50pct"] < 0.03 and d["flag_95pct"] == q.MARGIN
    rng = random.Random(7)
    passed = sum(q.paired_drop(*_sim(rng, 2000, 0.666, 0.005, 0.10))["meets_floor"]
                 for _ in range(20))
    assert passed >= 19


def test_paired_drop_requires_same_items():
    with pytest.raises(ValueError):
        q.paired_drop({1: True, 2: True}, {1: True})


def test_quality_eval_states():
    ne = q.quality_eval(None, evaluated_by="t", items_sha256="x", reference_run=None)
    assert ne["state"] == "not_evaluated"
    r = q.paired_drop({1: True, 2: False}, {1: True, 2: False})
    e = q.quality_eval(r, evaluated_by="t", items_sha256="x", reference_run="ref")
    assert e["state"] == "evaluated" and e["meets_floor"] is True
    assert e["rules"]["suites"]["b14_mmlu"]["rules"] == "mmlu_letter_v1"


def _imports(path):
    import ast
    mods = set()
    for node in ast.walk(ast.parse(Path(path).read_text())):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods
