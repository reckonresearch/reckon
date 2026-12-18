"""bench/ranked_session.py dry runs against a mock endpoint, and B13a."""

import json
import subprocess
from pathlib import Path

import pytest

from bench import quality, ranked_session, sounding
from tests.mock_openai import MockServer

PIN = ranked_session.PINNED_REVISION
SNAP = f"/root/.cache/huggingface/hub/models--NousResearch--Meta-Llama-3-8B/snapshots/{PIN}"
FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def mmlu(tmp_path, monkeypatch):
    """A synthetic task set and item list: the harness path, not MMLU content."""
    d = tmp_path / "mmlu"
    d.mkdir()
    subjects = ["anatomy", "virology"]
    # q0 carries U+2028, as real MMLU rows do: the reader must not split on it.
    test = [{"subject": subjects[i % 2], "question": f"q{i}" + ("\u2028x" if i == 0 else ""),
             "choices": ["a", "b", "c", "d"], "answer": i % 4} for i in range(60)]
    dev = [{"subject": s, "question": f"d{s}{i}", "choices": ["a", "b", "c", "d"],
            "answer": i % 4} for s in subjects for i in range(5)]
    for name, rows in (("test", test), ("dev", dev)):
        (d / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    ids = [quality.item_id(r["question"], r["choices"]) for r in test]
    monkeypatch.setattr(quality, "load_items", lambda *a, **k: {
        "main": ids[:40], "pilot": ids[40:], "source": {}, "sha256": "synthetic"})
    return d


@pytest.fixture
def detected(monkeypatch):
    monkeypatch.setattr(sounding, "detect_silicon", lambda *a, **k: ("l40s", "NVIDIA L40S"))


def _args(server, out, *extra):
    return ranked_session.parser().parse_args([
        "--cell", "l40s_llama3-8b", "--family", "nvidia", "--silicon", "l40s",
        "--base-url", server.url, "--session-id", "dry-1", "--node-id", "mock-node",
        "--launch-command",
        "vllm serve <snapshot> --served-model-name NousResearch/Meta-Llama-3-8B",
        "--out", str(out), "--dry-run", *extra])


def test_dry_run_writes_records_and_sidecar_with_revision(tmp_path, mmlu, detected):
    srv = MockServer(ranked_session.PINNED_MODEL_ID, SNAP)
    try:
        out_dir = ranked_session.run_session(_args(
            srv, tmp_path / "out", "--mmlu-dir", str(mmlu), "--b14", "reference"))
    finally:
        srv.close()
    assert out_dir == tmp_path / "out" / "dry-run" / "l40s_llama3-8b" / "dry-1"
    side = json.loads((out_dir / "session.json").read_text())
    c = side["conditions"]
    assert c["model_revision"] == PIN and c["identity_level"] == "detected"
    assert c["serving_stack_version"] == "vllm==0.0.0-mock"
    assert side["node_id"] == "mock-node" and side["date"] == c["date"]
    assert side["dry_run"] is True and len(side["conditions_hash"]) == 64
    assert side["observed"]["served_root"] == SNAP and "served_root" not in c
    recs = [json.loads(x) for x in (out_dir / "records.jsonl").read_text().splitlines()]
    assert len(recs) == 1
    r = recs[0]
    assert r["model_revision"] == PIN and r["n_reps"] == 5 and r["source"] == "mock"
    assert r["interval_low"] <= r["median"] <= r["interval_high"]
    assert r["interval_basis"] in ("se", "floor") and isinstance(r["flags"], list)
    assert r["quality_eval"]["state"] == "evaluated"
    assert r["quality_eval"]["n"] == 20 and r["quality_eval"]["meets_floor"] is True
    ref = json.loads((out_dir / "b14_reference.json").read_text())
    assert ref["model_revision"] == PIN and ref["pilot_flip_rate"] == 0.0
    traces = sounding.load_jsonl(str(out_dir / "traces.jsonl"))
    assert {t.source for t in traces} == {"mock"}


def test_compare_against_reference(tmp_path, mmlu, detected):
    srv = MockServer(ranked_session.PINNED_MODEL_ID, SNAP)
    try:
        ref_dir = ranked_session.run_session(_args(
            srv, tmp_path / "a", "--mmlu-dir", str(mmlu), "--b14", "reference"))
        a = _args(srv, tmp_path / "b", "--mmlu-dir", str(mmlu), "--b14", "compare",
                  "--b14-reference", str(ref_dir / "b14_reference.json"))
        out_dir = ranked_session.run_session(a)
    finally:
        srv.close()
    q = json.loads((out_dir / "session.json").read_text())["quality_eval"]
    assert q["reference_run"] == "dry-1/b14_reference.json" and q["drop"] == 0.0


def test_other_revision_is_refused_before_any_measurement(tmp_path, mmlu, detected):
    other = "0" * 40
    srv = MockServer(ranked_session.PINNED_MODEL_ID, SNAP.replace(PIN, other))
    try:
        with pytest.raises(ranked_session.Refused, match="model revision mismatch"):
            ranked_session.run_session(_args(srv, tmp_path, "--mmlu-dir", str(mmlu),
                                             "--b14", "reference"))
        assert srv.completions == 0
    finally:
        srv.close()
    assert not any(tmp_path.rglob("records.jsonl"))


def test_explicit_revision_field_is_checked_too(tmp_path, detected):
    srv = MockServer(ranked_session.PINNED_MODEL_ID, "/models/llama",
                     extra_fields={"revision": "1" * 40})
    try:
        with pytest.raises(ranked_session.Refused, match="mismatch"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_unreported_revision_is_refused(tmp_path, detected):
    srv = MockServer(ranked_session.PINNED_MODEL_ID, "NousResearch/Meta-Llama-3-8B")
    try:
        with pytest.raises(ranked_session.Refused, match="reports no revision"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_other_model_is_refused(tmp_path, detected):
    srv = MockServer("NousResearch/Llama-3.2-1B", SNAP)
    try:
        with pytest.raises(ranked_session.Refused, match="does not serve"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_unpinned_arguments_are_refused(tmp_path):
    a = ranked_session.parser().parse_args([
        "--cell", "c", "--family", "nvidia", "--silicon", "l40s", "--session-id", "s",
        "--node-id", "n", "--launch-command", "x", "--b14", "skip",
        "--model-revision", "2" * 40])
    with pytest.raises(ranked_session.Refused, match="pinned"):
        ranked_session.run_session(a)


def test_identity_mismatch_refuses(monkeypatch):
    monkeypatch.setattr(sounding, "detect_silicon", lambda *a, **k: ("a100-80g", "NVIDIA A100"))
    with pytest.raises(ranked_session.Refused, match="identity mismatch"):
        ranked_session.verify_identity("l40s", "http://localhost:8000", dry_run=False)


def test_remote_or_undetectable_identity_refuses_outside_dry_run(monkeypatch):
    with pytest.raises(ranked_session.Refused, match="remote"):
        ranked_session.verify_identity("l40s", "http://10.0.0.5:8000", dry_run=False)
    monkeypatch.setattr(sounding, "detect_silicon", lambda *a, **k: None)
    with pytest.raises(ranked_session.Refused, match="no vendor tool"):
        ranked_session.verify_identity("l40s", "http://localhost:8000", dry_run=False)
    assert ranked_session.verify_identity(
        "l40s", "http://localhost:8000", dry_run=True)["identity_level"] == "not_detected"


def test_session_ids_are_never_reused(tmp_path, mmlu, detected):
    srv = MockServer(ranked_session.PINNED_MODEL_ID, SNAP)
    try:
        ranked_session.run_session(_args(srv, tmp_path, "--b14", "skip"))
        with pytest.raises(ranked_session.Refused, match="never reused"):
            ranked_session.run_session(_args(srv, tmp_path, "--b14", "skip"))
    finally:
        srv.close()


# ------------------------------------------------------------------- B13a

def test_rocm_fixture_returns_fleet_key():
    raw = sounding.parse_rocm_smi((FIX / "rocm_smi_showproductname_mi300x.txt").read_text())
    assert raw == "AMD Instinct MI300X OAM" and sounding.fleet_key_for(raw) == "mi300x"


def _only_rocm(monkeypatch):
    text = (FIX / "rocm_smi_showproductname_mi300x.txt").read_text()
    import shutil
    monkeypatch.setattr(shutil, "which", lambda t: "/usr/bin/rocm-smi" if t == "rocm-smi" else None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 0, stdout=text, stderr=""))


def test_rocm_detection_through_detect_silicon(monkeypatch):
    _only_rocm(monkeypatch)
    assert sounding.detect_silicon() == ("mi300x", "AMD Instinct MI300X OAM")


def test_rocm_mismatch_refuses_as_on_nvidia(monkeypatch):
    _only_rocm(monkeypatch)
    with pytest.raises(SystemExit, match="mi300x"):
        sounding.resolve_silicon_provenance("h100-sxm", "http://localhost:8000")
    assert sounding.resolve_silicon_provenance("mi300x", "http://localhost:8000") == "captured"


def test_rocm_hex_model_only_is_not_a_name():
    out = "GPU[0]\t\t: Card Series: \t\tN/A\nGPU[0]\t\t: Card Model: \t\t0x74a1\n"
    assert sounding.parse_rocm_smi(out) == ""


def test_schema_stays_5():
    assert sounding.SCHEMA_VERSION == 5
