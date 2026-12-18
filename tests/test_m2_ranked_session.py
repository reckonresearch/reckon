"""bench/ranked_session.py dry runs against bench.mock_server, and B13a."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from bench import quality, ranked_session, sounding
from bench.mock_server import MockServer

PIN = ranked_session.PINNED_REVISION
SWAP_PIN = ranked_session.SWAP_REVISION
SNAP = f"/hf/models--NousResearch--Meta-Llama-3-8B/snapshots/{PIN}"
SWAP_SNAP = f"/hf/models--NousResearch--Llama-3.2-1B/snapshots/{SWAP_PIN}"
FIX = Path(__file__).resolve().parent / "fixtures"
REPO = Path(__file__).resolve().parent.parent


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _launch(model_id, port, key, accuracy):
    return (f'cd "{REPO}" && exec "{sys.executable}" -m bench.mock_server serve '
            f'--model-id {model_id} --root "$SNAP" --port {port} '
            f'--answer-key "{key}" --accuracy {accuracy}')


@pytest.fixture
def mmlu(tmp_path, monkeypatch):
    """A synthetic task set and item list: the harness path, not MMLU content."""
    d = tmp_path / "mmlu"
    d.mkdir()
    subjects = ["anatomy", "virology"]
    # q0 carries U+2028, as real MMLU rows do: the reader must not split on it.
    test = [{"subject": subjects[i % 2], "question": f"q{i}" + ("\u2028x" if i == 0 else ""),
             "choices": ["a", "b", "c", "d"], "answer": i % 4} for i in range(40)]
    dev = [{"subject": s, "question": f"d{s}{i}", "choices": ["a", "b", "c", "d"],
            "answer": i % 4} for s in subjects for i in range(5)]
    for name, rows in (("test", test), ("dev", dev)):
        (d / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (d / "key.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                         for r in test[:20]), encoding="utf-8")
    ids = [quality.item_id(r["question"], r["choices"]) for r in test]
    monkeypatch.setattr(quality, "load_items", lambda *a, **k: {
        "main": ids[:20], "pilot": ids[20:], "source": {}, "sha256": "synthetic"})
    return d


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(ranked_session, "repo_state",
                        lambda out: {"sha": "a" * 40, "dirty": []})
    monkeypatch.setattr(sounding, "detect_silicon", lambda *a, **k: ("h100-sxm", "NVIDIA H100"))


def _args(mmlu, out, *extra, acc8=0.65, acc1=0.40, rev=PIN, session="dry-1"):
    port = _port()
    key = mmlu / "key.jsonl"
    snap = SNAP.replace(PIN, rev)
    return ranked_session.parser().parse_args([
        "--cell", "h100-sxm_llama3-8b", "--family", "nvidia", "--silicon", "h100-sxm",
        "--base-url", f"http://localhost:{port}", "--session-id", session,
        "--node-id", "mock-node", "--snapshot", snap,
        "--launch-command", _launch("NousResearch/Meta-Llama-3-8B", port, key, acc8),
        "--swap-snapshot", SWAP_SNAP,
        "--swap-launch-command", _launch("NousResearch/Llama-3.2-1B", port, key, acc1),
        "--server-timeout", "60", "--mmlu-dir", str(mmlu),
        "--out", str(out), "--dry-run", *extra])


def test_reference_session_runs_swap_and_writes_revision_everywhere(tmp_path, mmlu, clean):
    out_dir = ranked_session.run_session(_args(mmlu, tmp_path / "out", "--b14", "reference"))
    assert out_dir == tmp_path / "out" / "dry-run" / "h100-sxm_llama3-8b" / "dry-1"
    side = json.loads((out_dir / "session.json").read_text())
    c = side["conditions"]
    assert c["model_revision"] == PIN and c["identity_level"] == "detected"
    assert c["serving_stack_version"] == "vllm==0.0.0-mock"
    assert side["repo_sha"] == "a" * 40 and side["repo_clean"] is True
    assert side["observed"]["served_root"] == SNAP and "served_root" not in c
    assert side["node_id"] == "mock-node" and len(side["conditions_hash"]) == 64
    recs = [json.loads(x) for x in (out_dir / "records.jsonl").read_text().splitlines()]
    assert len(recs) == 1 and recs[0]["model_revision"] == PIN
    assert recs[0]["repo_sha"] == "a" * 40 and recs[0]["source"] == "mock"
    q = recs[0]["quality_eval"]
    assert q["state"] == "evaluated" and q["n"] == 20 and q["meets_floor"] is True
    ref = json.loads((out_dir / "b14_reference.json").read_text())
    assert ref["reference_accuracy"] == pytest.approx(0.65) and ref["pilot_flip_rate"] == 0.0
    swap = side["b14_swap"]
    assert swap["model_revision"] == SWAP_PIN and swap["gap"] == pytest.approx(0.25)
    assert swap["status"] == "swap flagged below floor"
    assert swap["decision"]["meets_floor"] is False
    logs = sorted(x.name for x in out_dir.glob("server-*.log"))
    assert logs == ["server-1-8b.log", "server-2-swap-1b.log", "server-3-8b-after-swap.log"]
    assert {t.source for t in sounding.load_jsonl(str(out_dir / "traces.jsonl"))} == {"mock"}


def test_swap_gap_under_5_points_is_not_testable_never_a_pass(tmp_path, mmlu, clean):
    out_dir = ranked_session.run_session(
        _args(mmlu, tmp_path, "--b14", "reference", acc1=0.65))
    swap = json.loads((out_dir / "session.json").read_text())["b14_swap"]
    assert swap["gap"] == pytest.approx(0.0) and swap["status"] == "swap not testable"


def test_sanity_stop_before_the_sweep(tmp_path, mmlu, clean):
    with pytest.raises(ranked_session.SanityStop, match="SANITY STOP"):
        ranked_session.run_session(_args(mmlu, tmp_path, "--b14", "reference", acc8=0.50))
    out_dir = tmp_path / "dry-run" / "h100-sxm_llama3-8b" / "dry-1"
    stop = json.loads((out_dir / "STOPPED.json").read_text())
    assert "not a registered claim" in stop["reason"]
    assert not (out_dir / "traces.jsonl").exists() and not (out_dir / "records.jsonl").exists()
    assert not (out_dir / "b14_swap.json").exists()


def test_sanity_stop_exits_nonzero_from_the_cli(tmp_path, mmlu, clean, monkeypatch):
    a = _args(mmlu, tmp_path, "--b14", "reference", acc8=0.80)
    monkeypatch.setattr(ranked_session, "parser",
                        lambda: type("P", (), {"parse_args": lambda self, argv=None: a})())
    with pytest.raises(SystemExit) as e:
        ranked_session.main([])
    assert e.value.code == 3


def test_compare_against_reference(tmp_path, mmlu, clean):
    ref_dir = ranked_session.run_session(_args(mmlu, tmp_path / "a", "--b14", "reference"))
    out_dir = ranked_session.run_session(_args(
        mmlu, tmp_path / "b", "--b14", "compare",
        "--b14-reference", str(ref_dir / "b14_reference.json")))
    q = json.loads((out_dir / "session.json").read_text())["quality_eval"]
    assert q["reference_run"] == "dry-1/b14_reference.json" and q["drop"] == 0.0
    assert q["status"] == "compared"


def test_other_revision_is_refused_before_any_measurement(tmp_path, mmlu, clean):
    with pytest.raises(ranked_session.Refused, match="model revision mismatch"):
        ranked_session.run_session(_args(mmlu, tmp_path, "--b14", "reference", rev="0" * 40))
    out_dir = tmp_path / "dry-run" / "h100-sxm_llama3-8b" / "dry-1"
    assert not (out_dir / "b14_reference.json").exists()
    assert not any(tmp_path.rglob("records.jsonl"))
    assert "server-1-8b.log" in [x.name for x in out_dir.iterdir()]


def test_server_is_stopped_on_refusal(tmp_path, mmlu, clean):
    a = _args(mmlu, tmp_path, "--b14", "reference", rev="0" * 40)
    with pytest.raises(ranked_session.Refused):
        ranked_session.run_session(a)
    assert not ranked_session.Server(a.base_url, None, tmp_path, 1).answering()


def test_running_server_is_refused(tmp_path, mmlu, clean):
    a = _args(mmlu, tmp_path, "--b14", "skip")
    port = int(a.base_url.rsplit(":", 1)[1])
    srv = MockServer(ranked_session.PINNED_MODEL_ID, SNAP, port=port)
    try:
        with pytest.raises(ranked_session.Refused, match="already answers"):
            ranked_session.run_session(a)
    finally:
        srv.close()


def test_explicit_revision_field_is_checked_too():
    srv = MockServer(ranked_session.PINNED_MODEL_ID, "/models/llama",
                     extra_fields={"revision": "1" * 40})
    try:
        with pytest.raises(ranked_session.Refused, match="mismatch"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_unreported_revision_is_refused():
    srv = MockServer(ranked_session.PINNED_MODEL_ID, "NousResearch/Meta-Llama-3-8B")
    try:
        with pytest.raises(ranked_session.Refused, match="reports no revision"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_other_model_is_refused():
    srv = MockServer("NousResearch/Llama-3.2-1B", SNAP)
    try:
        with pytest.raises(ranked_session.Refused, match="does not serve"):
            ranked_session.verify_model_revision(srv.url, ranked_session.PINNED_MODEL_ID, PIN)
    finally:
        srv.close()


def test_unpinned_arguments_and_missing_swap_are_refused(tmp_path, mmlu):
    a = _args(mmlu, tmp_path, "--b14", "skip")
    a.model_revision = "2" * 40
    with pytest.raises(ranked_session.Refused, match="pinned"):
        ranked_session.run_session(a)
    b = _args(mmlu, tmp_path, "--b14", "reference")
    b.swap_snapshot = None
    with pytest.raises(ranked_session.Refused, match="swap"):
        ranked_session.run_session(b)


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


def test_session_ids_are_never_reused(tmp_path, mmlu, clean):
    ranked_session.run_session(_args(mmlu, tmp_path, "--b14", "skip"))
    with pytest.raises(ranked_session.Refused, match="never reused"):
        ranked_session.run_session(_args(mmlu, tmp_path, "--b14", "skip"))


# ------------------------------------------------------------ checkout state

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def test_dirty_checkout_is_refused_and_sha_recorded(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "a.py")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    monkeypatch.setattr(ranked_session, "REPO", repo)
    out = repo / "data" / "ranked"
    st = ranked_session.repo_state(out)
    assert len(st["sha"]) == 40 and st["dirty"] == []
    (out / "cell" / "s1").mkdir(parents=True)
    (out / "cell" / "s1" / "records.jsonl").write_text("{}\n")
    assert ranked_session.repo_state(out)["dirty"] == []      # the session's own output
    (repo / "a.py").write_text("x = 2\n")
    (repo / "new.py").write_text("")
    dirty = ranked_session.repo_state(out)["dirty"]
    assert any("a.py" in d for d in dirty) and any("new.py" in d for d in dirty)


def test_run_session_refuses_dirty_checkout(tmp_path, mmlu, monkeypatch):
    monkeypatch.setattr(ranked_session, "repo_state",
                        lambda out: {"sha": "a" * 40, "dirty": [" M bench/sounding.py"]})
    with pytest.raises(ranked_session.Refused, match="dirty"):
        ranked_session.run_session(_args(mmlu, tmp_path, "--b14", "skip"))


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
