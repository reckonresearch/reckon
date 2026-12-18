"""One ranked session on one pod: identity, revision, B14, sweep, records.

The session launches its own server from the registered launch command, so
the command recorded in the conditions is the command that ran. In order,
refusing at the first failure:

1. Checkout. The reckon checkout must be clean (nothing modified, nothing
   untracked outside the output directory). Its commit SHA goes into the
   sidecar.
2. Identity. The vendor tool (nvidia-smi, rocm-smi) on this box must name the
   declared silicon. A mismatch or an unreadable identity refuses.
3. Server. Nothing may already answer on --base-url. The session runs
   --launch-command with $SNAP set to --snapshot, waits for /v1/models, and
   checks the served model is NousResearch/Meta-Llama-3-8B at revision
   315b20096dc791d381d514deb5f8bd9c8d6d3061 (read from the reported snapshot
   path or an explicit revision field). Another model, another revision or no
   readable revision refuses, as an identity mismatch does.
4. B14 (registrations/B14_QUALITY_FLOOR.md).
   - reference: the 200-item sizing pilot twice (flip rate sets 2,000 or
     3,000 items, or B14 is not offered), then the main set as the reference
     run, then the main set again as this deployment. SANITY STOP: the
     reference accuracy must lie in 62.0% to 71.0%, or the session stops
     before the sweep. Then the registered swap: the 8B server is stopped,
     NousResearch/Llama-3.2-1B at revision
     a9745ffc3556f145a830ac0c203509ba860582a3 is served from --swap-snapshot
     with --swap-launch-command, the same items run, and the gap and B14's
     decision are recorded; a gap under 5 points is "swap not testable",
     never a pass. The 8B server is then relaunched and its revision
     confirmed again.
   - compare: the main set once against the reference file.
5. The sounding sweep at 10 kept repetitions per configuration (11
   executions; the first chronological one is discarded as warm-up).
6. Records (console contract, one per configuration, model_revision in each)
   and a sidecar with repo SHA, session id, date, node id, conditions
   (model_revision among them) and the B14 outcome. The server is stopped on
   every exit path.

--dry-run uses the same path against bench.mock_server, with a one-cell grid
and at most 20 B14 items, tolerates an undetectable identity, and writes under
<out>/dry-run/ with every record labeled mock. Nothing from a dry run is a
measurement.

Standard library only.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from bench import quality, sounding
from bench.repeatability import build_record, group_traces

PINNED_MODEL_ID = quality.REFERENCE["model_id"]
PINNED_REVISION = quality.REFERENCE["revision"]
SWAP_MODEL_ID = quality.SWAP["model_id"]
SWAP_REVISION = quality.SWAP["revision"]
SWEEP_KEPT_REPS = 10
SWAP_MIN_GAP = 0.05          # registered in P5: a gap under 5 points is "not testable"
# SANITY STOP, not a registered claim. Meta reports 66.6 on MMLU 5-shot for
# the base Llama 3 8B; a reference run outside this band means the prompts,
# the scoring or the server are wrong, and nothing after it is worth renting.
SANITY_ACCURACY = (0.620, 0.710)
REPO = Path(__file__).resolve().parent.parent
_SNAPSHOT = re.compile(r"snapshots/([0-9a-f]{40})")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0")


class Refused(SystemExit):
    """A precondition failed. Nothing was measured."""


# ------------------------------------------------------------------- HTTP

def _get_json(base_url: str, path: str, api_key: str | None, timeout: int = 30):
    u = urlparse(base_url)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    try:
        conn.request("GET", path, headers=sounding._auth_headers(api_key))
        r = conn.getresponse()
        body = r.read()
        return r.status, (json.loads(body) if r.status == 200 else None)
    finally:
        conn.close()


def complete_once(base_url: str, model_id: str, prompt: str, api_key=None) -> str:
    """One greedy completion, one token. Returns the raw text."""
    u = urlparse(base_url)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=300)
    try:
        conn.request("POST", "/v1/completions", json.dumps({
            "model": model_id, "prompt": prompt, "max_tokens": 1,
            "temperature": 0.0, "seed": 0}), sounding._auth_headers(api_key))
        r = conn.getresponse()
        body = r.read()
        if r.status != 200:
            raise RuntimeError(f"completion returned {r.status}: {body[:200]!r}")
        return json.loads(body)["choices"][0].get("text", "")
    finally:
        conn.close()


# ------------------------------------------------------------ preconditions

def served_revision(entry: dict) -> str | None:
    """Revision of a /v1/models entry: an explicit field if the server gives
    one, else the snapshot hash in the loaded path."""
    for k in ("revision", "model_revision"):
        if entry.get(k):
            return str(entry[k])
    m = _SNAPSHOT.search(str(entry.get("root") or ""))
    return m.group(1) if m else None


def verify_model_revision(base_url: str, model_id: str, revision: str,
                          api_key: str | None = None) -> dict:
    """Refuse unless the server serves model_id at exactly revision."""
    try:
        status, doc = _get_json(base_url, "/v1/models", api_key)
    except OSError as exc:
        raise Refused(f"could not reach {base_url}/v1/models: {exc}") from exc
    if status != 200 or doc is None:
        raise Refused(f"GET /v1/models returned {status}; cannot confirm the served "
                      f"model or its revision, so nothing is measured.")
    entries = doc.get("data", [])
    match = [e for e in entries if e.get("id") == model_id]
    if not match:
        raise Refused(f"server does not serve {model_id!r}; it serves "
                      f"{[e.get('id') for e in entries] or '(nothing)'}.")
    got = served_revision(match[0])
    if got is None:
        raise Refused(
            f"server serves {model_id!r} but reports no revision (root "
            f"{match[0].get('root')!r}). Serve the Hugging Face snapshot "
            f"directory for revision {revision} so the revision is readable, "
            f"then rerun.")
    if got != revision:
        raise Refused(
            f"model revision mismatch: server reports {got}, the ranked sweep "
            f"is pinned to {revision}. Every timing would be real and every "
            f"record would describe weights this registration did not name.")
    return {"model_id": model_id, "model_revision": got, "root": match[0].get("root")}


def serving_stack_version(base_url: str, api_key=None) -> str | None:
    try:
        status, doc = _get_json(base_url, "/version", api_key)
    except OSError:
        return None
    return f"vllm=={doc['version']}" if status == 200 and doc and doc.get("version") else None


def verify_identity(silicon: str, base_url: str, dry_run: bool) -> dict:
    host = urlparse(base_url).hostname or ""
    if host not in LOCAL_HOSTS:
        if dry_run:
            return {"identity_level": "not_detected", "raw": None}
        raise Refused(f"server is remote ({host}); a ranked session runs on the box "
                      f"it measures so the vendor tool can name the silicon.")
    found = sounding.detect_silicon()
    if found is None:
        if dry_run:
            return {"identity_level": "not_detected", "raw": None}
        raise Refused("no vendor tool (nvidia-smi, rocm-smi) answered on this box; "
                      "a ranked row needs a detected identity.")
    key, raw = found
    if key != silicon:
        raise Refused(f"identity mismatch: --silicon {silicon!r}, the vendor tool "
                      f"reports {raw!r} ({key!r}). Nothing is measured.")
    return {"identity_level": "detected", "raw": raw}


# ------------------------------------------------------------------ checkout

def repo_state(out: Path) -> dict:
    """Commit SHA and dirtiness of the reckon checkout. Untracked files under
    the output directory are the session's own and do not count."""
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                              text=True, check=True).stdout
    try:
        sha = git("rev-parse", "HEAD").strip()
        status = git("status", "--porcelain", "--untracked-files=all")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise Refused(f"{REPO} is not a git checkout; the session records the "
                      f"repo SHA and cannot run without one") from exc
    try:
        out_rel = Path(out).resolve().relative_to(REPO).as_posix().rstrip("/") + "/"
    except ValueError:
        out_rel = None
    dirty = []
    for line in status.splitlines():
        path = line[3:].strip().strip('"')
        if out_rel and (path + "/").startswith(out_rel):
            continue
        dirty.append(line)
    return {"sha": sha, "dirty": dirty}


# ------------------------------------------------------------------- server

class Server:
    """A server process this session launched and will stop."""

    def __init__(self, base_url, api_key, log_dir: Path, timeout: float):
        self.base_url, self.api_key = base_url, api_key
        self.log_dir, self.timeout = log_dir, timeout
        self.proc = None
        self.n = 0

    def answering(self) -> bool:
        try:
            status, _ = _get_json(self.base_url, "/v1/models", self.api_key, timeout=3)
            return status == 200
        except OSError:
            return False

    def start(self, command: str, snapshot: str, label: str):
        if self.answering():
            raise Refused(f"something already answers on {self.base_url}; stop it. "
                          f"The session launches its own server so the recorded "
                          f"launch command is the one that ran.")
        self.n += 1
        log = open(self.log_dir / f"server-{self.n}-{label}.log", "w")
        self.proc = subprocess.Popen(["bash", "-c", command], stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True,
                                     env={**os.environ, "SNAP": snapshot})
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise Refused(f"{label} server exited with {self.proc.returncode} "
                              f"before answering; see {log.name}")
            if self.answering():
                return
            time.sleep(1)
        self.stop()
        raise Refused(f"{label} server did not answer within {self.timeout:.0f}s")

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=120)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait(timeout=30)
        self.proc = None
        deadline = time.monotonic() + 60
        while self.answering() and time.monotonic() < deadline:
            time.sleep(0.5)


# ------------------------------------------------------------------- B14

class SanityStop(Refused):
    """SANITY STOP, not a registered claim: the reference run is implausible."""


def _run_items(base_url, model_id, ids, rows, shots, api_key, workers):
    def one(i):
        row = rows[i]
        return i, complete_once(base_url, model_id,
                                quality.build_prompt(row, shots[row["subject"]]), api_key)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        raws = dict(ex.map(one, ids))
    scored = quality.score_outputs(raws, rows)
    return {i: scored[i]["correct"] for i in ids}, raws


def _accuracy(run: dict) -> float:
    return sum(run.values()) / len(run)


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=1) + "\n")


def b14_reference(a, server: Server, out_dir: Path, task: dict) -> dict:
    """Pilot, reference, identical deployment, sanity stop, swap. Leaves the
    8B server running at the pinned revision on success."""
    items, rows, shots = task["items"], task["rows"], task["shots"]
    lim = a.b14_limit or None
    pilot_ids = items["pilot"][:lim]

    def go(model_id, ids):
        return _run_items(a.base_url, model_id, ids, rows, shots, a.api_key, a.b14_workers)

    p1, _ = go(a.model_id, pilot_ids)
    p2, _ = go(a.model_id, pilot_ids)
    flip = quality.flip_rate(p1, p2)
    n = quality.item_count_for_flip_rate(flip)
    doc = {"model_id": a.model_id, "model_revision": PINNED_REVISION,
           "session_id": a.session_id, "items_sha256": items["sha256"],
           "pilot_items": len(pilot_ids), "pilot_flip_rate": flip, "item_count": n}
    print(f"B14 pilot: flip rate {flip:.3f} on {len(pilot_ids)} items -> item count {n}")
    if n is None:
        doc["status"] = "not offered: pilot flip rate above 15%"
        _write(out_dir / "b14_reference.json", doc)
        return {"quality": None, "status": doc["status"], "swap": None}

    ids = items["main"][: min(n, lim) if lim else n]
    ref, ref_raw = go(a.model_id, ids)
    acc = _accuracy(ref)
    print(f"B14 reference accuracy on the main set: {acc:.1%} ({len(ids)} items; "
          f"Meta reports 66.6% for MMLU 5-shot)")
    lo, hi = SANITY_ACCURACY
    if not lo <= acc <= hi:
        reason = (f"SANITY STOP (not a registered claim): reference accuracy "
                  f"{acc:.1%} on {len(ids)} items lies outside {lo:.1%} to {hi:.1%}. "
                  f"The prompts, the scoring or the server are wrong; the session "
                  f"stops before the sweep.")
        doc.update(status="sanity stop", reference_accuracy=acc, answers=ref, raw=ref_raw)
        _write(out_dir / "b14_reference.json", doc)
        _write(out_dir / "STOPPED.json", {"reason": reason, "stage": "b14 reference"})
        raise SanityStop(reason)
    dep, _ = go(a.model_id, ids)
    doc.update(status="reference", reference_accuracy=acc, answers=ref, raw=ref_raw)
    _write(out_dir / "b14_reference.json", doc)
    identical = quality.paired_drop(ref, dep)

    # The registered swap: same items, the 1B at its pinned revision.
    server.stop()
    server.start(a.swap_launch_command, a.swap_snapshot, "swap-1b")
    swap_rev = verify_model_revision(a.base_url, SWAP_MODEL_ID, SWAP_REVISION, a.api_key)
    swap, _ = go(SWAP_MODEL_ID, ids)
    server.stop()
    gap = acc - _accuracy(swap)
    decision = quality.paired_drop(ref, swap)
    if gap < SWAP_MIN_GAP:
        status = "swap not testable"
    elif decision["meets_floor"]:
        status = "swap not flagged"
    else:
        status = "swap flagged below floor"
    swap_doc = {"model_id": SWAP_MODEL_ID, "model_revision": swap_rev["model_revision"],
                "launch_command": a.swap_launch_command, "gap": gap,
                "swap_accuracy": _accuracy(swap), "decision": decision, "status": status,
                "answers": swap}
    _write(out_dir / "b14_swap.json", swap_doc)
    print(f"B14 swap: gap {gap:+.1%}, {status}")

    server.start(a.launch_command, a.snapshot, "8b-after-swap")
    verify_model_revision(a.base_url, a.model_id, PINNED_REVISION, a.api_key)
    print(f"8B server relaunched; revision {PINNED_REVISION} confirmed again")
    return {"quality": identical, "status": "reference",
            "swap": {k: v for k, v in swap_doc.items() if k != "answers"},
            "reference_run": f"{a.session_id}/b14_reference.json"}


def b14_compare(a, out_dir: Path, task: dict) -> dict:
    items, rows, shots = task["items"], task["rows"], task["shots"]
    ref_doc = json.loads(Path(a.b14_reference).read_text())
    if ref_doc.get("model_revision") != PINNED_REVISION:
        raise Refused(f"B14 reference revision {ref_doc.get('model_revision')} is not "
                      f"the pinned {PINNED_REVISION}")
    if ref_doc.get("items_sha256") != items["sha256"]:
        raise Refused("B14 reference was drawn from a different item list")
    if ref_doc.get("status") != "reference":
        raise Refused(f"B14 reference is not usable: {ref_doc.get('status')}")
    ref = ref_doc["answers"]
    dep, _ = _run_items(a.base_url, a.model_id, list(ref), rows, shots, a.api_key,
                        a.b14_workers)
    _write(out_dir / "b14_deployment.json", {"session_id": a.session_id, "answers": dep})
    return {"quality": quality.paired_drop(ref, dep), "status": "compared", "swap": None,
            "reference_run": f"{ref_doc['session_id']}/b14_reference.json"}


def load_task(mmlu_dir: str) -> dict:
    items = quality.load_items()
    rows = quality.index_rows(_jsonl(Path(mmlu_dir) / "test.jsonl"))
    shots = quality.dev_shots(_jsonl(Path(mmlu_dir) / "dev.jsonl"))
    missing = [i for i in items["main"] + items["pilot"] if i not in rows]
    if missing:
        raise Refused(f"{len(missing)} registered B14 items are absent from "
                      f"{mmlu_dir}/test.jsonl; export with python -m bench.mmlu_export")
    return {"items": items, "rows": rows, "shots": shots}


# ----------------------------------------------------------------- session

def _jsonl(path: Path) -> list:
    # Split on "\n" only: MMLU text holds U+2028 and other characters that
    # str.splitlines() treats as line ends, which cuts a JSON line in two.
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_arguments(a) -> None:
    if a.model_id != PINNED_MODEL_ID or a.model_revision != PINNED_REVISION:
        raise Refused(f"ranked sessions are pinned to {PINNED_MODEL_ID}@{PINNED_REVISION}; "
                      f"got {a.model_id}@{a.model_revision}")
    if a.b14 == "compare" and not a.b14_reference:
        raise Refused("--b14 compare needs --b14-reference")
    if a.b14 == "reference" and not (a.swap_snapshot and a.swap_launch_command):
        raise Refused("--b14 reference runs the registered 1B swap: give --swap-snapshot "
                      "and --swap-launch-command")
    if a.b14 != "skip" and not a.mmlu_dir:
        raise Refused("--mmlu-dir is required unless --b14 skip")


def run_session(a) -> Path:
    check_arguments(a)
    repo = repo_state(Path(a.out))
    if repo["dirty"]:
        raise Refused("the reckon checkout is dirty; a ranked session runs from a clean "
                      "checkout of a merge commit:\n  " + "\n  ".join(repo["dirty"][:20]))
    ident = verify_identity(a.silicon, a.base_url, a.dry_run)
    task = load_task(a.mmlu_dir) if a.b14 != "skip" else None
    if a.dry_run and a.b14 != "skip":
        a.b14_limit = min(a.b14_limit or 20, 20)

    root = Path(a.out) / ("dry-run" if a.dry_run else "")
    out_dir = root / a.cell / a.session_id
    if out_dir.exists() and any(out_dir.iterdir()):
        raise Refused(f"{out_dir} already holds a session; session ids are never reused")
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    server = Server(a.base_url, a.api_key, out_dir, a.server_timeout)
    try:
        server.start(a.launch_command, a.snapshot, "8b")
        rev = verify_model_revision(a.base_url, a.model_id, a.model_revision, a.api_key)
        reported_stack = serving_stack_version(a.base_url, a.api_key)
        if a.serving_stack and reported_stack and a.serving_stack != reported_stack:
            raise Refused(f"--serving-stack {a.serving_stack} but the server reports "
                          f"{reported_stack}")
        stack = reported_stack or a.serving_stack
        if not stack:
            raise Refused("serving-stack version unknown: the server has no /version and "
                          "--serving-stack was not given")

        b14 = {"quality": None, "status": "skipped", "swap": None, "reference_run": None}
        if a.b14 == "reference":
            b14 = b14_reference(a, server, out_dir, task)
        elif a.b14 == "compare":
            b14 = b14_compare(a, out_dir, task)
        quality_block = None
        if a.b14 != "skip":
            quality_block = quality.quality_eval(
                b14["quality"], evaluated_by=f"sounding ranked_session, session "
                f"{a.session_id}", items_sha256=task["items"]["sha256"],
                reference_run=b14.get("reference_run"))
            quality_block["status"] = b14["status"]

        cached, _, _ = sounding.probe_prefix_caching(a.base_url, a.model_id, a.api_key)
        grid = dict(sounding.DEFAULT_GRID)
        grid["reps"] = SWEEP_KEPT_REPS + 1
        if a.dry_run:
            grid.update(batch=[1], prompt=[512], output=[128], reps=6)
        sweep_args = SimpleNamespace(
            seed=a.seed, mock=False, grid=grid, silicon=a.silicon, model=a.model,
            base_url=a.base_url, model_id=a.model_id, api_key=a.api_key,
            weight_bytes=2.0, kv_bytes=2.0,
            silicon_provenance="captured" if ident["identity_level"] == "detected"
            else "self_reported", prefix_caching=cached)
        traces = sounding.run_sweep(sweep_args)
    finally:
        server.stop()

    if a.dry_run:
        traces = [t.__class__(**{**t.__dict__, "source": "mock",
                                 "silicon_provenance": "mock"}) for t in traces]
    trace_path = out_dir / "traces.jsonl"
    sounding.save_jsonl(traces, str(trace_path))

    conditions = {
        "cell": a.cell, "family": a.family, "silicon": a.silicon,
        "identity_level": ident["identity_level"],
        "model": a.model, "model_id": a.model_id,
        "model_revision": rev["model_revision"],
        "precision": "bf16", "serving_stack_version": stack,
        "launch_command": a.launch_command,
        "grid": {k: grid[k] for k in ("batch", "prompt", "output")},
        "kept_reps": grid["reps"] - 1, "sweep_seed": a.seed,
        "session_id": a.session_id, "date": started[:10], "node_id": a.node_id,
        "started_utc": started,
    }
    price = a.price_hr if a.price_hr is not None else sounding.FLEET[a.silicon].base_price_hr
    records = []
    for (b, p, o), reps in sorted(group_traces(traces).items()):
        rec = build_record({"batch": b, "prompt": p, "output": o}, reps,
                           price_hr=price, price_basis=a.price_basis,
                           drift=None, quality=quality_block,
                           identity_level=ident["identity_level"],
                           model_revision=rev["model_revision"])
        rec.update(cell=a.cell, session_id=a.session_id, repo_sha=repo["sha"], reps=reps,
                   source="mock" if a.dry_run else "measured")
        records.append(rec)
    rec_path = out_dir / "records.jsonl"
    rec_path.write_text("".join(json.dumps(r) + "\n" for r in records))

    from bench.drift import conditions_hash
    sidecar = {
        "session_id": a.session_id, "date": started[:10], "node_id": a.node_id,
        "cell": a.cell, "family": a.family, "dry_run": a.dry_run,
        "repo_sha": repo["sha"], "repo_clean": True,
        "conditions": conditions, "conditions_hash": conditions_hash(conditions),
        # Observed on the box, not set by the operator: they can differ between
        # pods with identical conditions, so they stay out of the hash.
        "observed": {"silicon_raw": ident["raw"], "served_root": rev["root"],
                     "prefix_caching_probe": cached},
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": {"traces.jsonl": _sha(trace_path), "records.jsonl": _sha(rec_path)},
        "quality_eval": quality_block,
        "b14_swap": b14["swap"],
        "registrations": ["registrations/B14_QUALITY_FLOOR.md",
                          "registrations/B17_DRIFT.md", "registrations/B17_REPEATABILITY.md"],
    }
    _write(out_dir / "session.json", sidecar)
    print(f"wrote {len(records)} records, {len(traces)} traces -> {out_dir}")
    return out_dir


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cell", required=True)
    p.add_argument("--family", required=True, choices=["nvidia", "amd"])
    p.add_argument("--silicon", required=True, choices=sorted(sounding.FLEET))
    p.add_argument("--model", default="llama3-8b")
    p.add_argument("--model-id", default=PINNED_MODEL_ID)
    p.add_argument("--model-revision", default=PINNED_REVISION)
    p.add_argument("--snapshot", required=True,
                   help="the 8B snapshot directory; exported as $SNAP to the launch command")
    p.add_argument("--launch-command", required=True,
                   help="the registered server launch line, using \"$SNAP\"")
    p.add_argument("--swap-snapshot", help="1B snapshot directory (--b14 reference)")
    p.add_argument("--swap-launch-command", help="1B launch line, using \"$SNAP\"")
    p.add_argument("--server-timeout", type=float, default=1800.0)
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--api-key", default=os.environ.get("BERTH_API_KEY"))
    p.add_argument("--session-id", required=True)
    p.add_argument("--node-id", required=True, help="provider node or host id")
    p.add_argument("--serving-stack", help="e.g. vllm==0.35.0, checked against /version")
    p.add_argument("--price-hr", type=float, help="default: berth.silicon base_price_hr")
    p.add_argument("--price-basis", default="berth.silicon base_price_hr, on-demand list (CONFIG)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--b14", choices=["reference", "compare", "skip"], default="compare")
    p.add_argument("--b14-reference", help="b14_reference.json from the reference session")
    p.add_argument("--mmlu-dir", help="output of python -m bench.mmlu_export")
    p.add_argument("--b14-workers", type=int, default=32)
    p.add_argument("--b14-limit", type=int, default=0, help=argparse.SUPPRESS)
    p.add_argument("--out", default="data/ranked")
    p.add_argument("--dry-run", action="store_true")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        run_session(a)
    except Refused as r:
        print(f"{'STOPPED' if isinstance(r, SanityStop) else 'REFUSED'}: {r}",
              file=sys.stderr)
        raise SystemExit(3 if isinstance(r, SanityStop) else 2) from None


if __name__ == "__main__":
    main()
