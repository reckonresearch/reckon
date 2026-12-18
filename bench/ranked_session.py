"""One ranked session on one pod: identity, revision, sweep, B14, records.

    python -m bench.ranked_session --cell l40s_llama3-8b --silicon l40s \\
        --session-id l40s-s1 --node-id <provider node> \\
        --launch-command "<the exact vllm serve line>" \\
        --mmlu-dir ~/b14-data --b14 compare --b14-reference <file> \\
        --base-url http://localhost:8000 --out data/ranked

In order, and refusing at the first failure, before any sweep time is spent:

1. Identity. The server must run on this machine, and the vendor tool
   (nvidia-smi, rocm-smi) must name the declared silicon. A mismatch or an
   unreadable identity refuses: a ranked row needs identity_level detected.
2. Model and revision. GET /v1/models must serve NousResearch/Meta-Llama-3-8B,
   and its revision must be 315b20096dc791d381d514deb5f8bd9c8d6d3061, the
   revision pinned in registrations/B14_QUALITY_FLOOR.md. vLLM reports the
   loaded path as `root`; serving the Hugging Face snapshot directory makes
   the revision readable there (.../snapshots/<revision>). A server that
   reports no revision, or another one, is refused like an identity mismatch.
3. Serving-stack version from GET /version, recorded in the conditions.
4. The existing sounding sweep at 10 kept repetitions per configuration
   (11 executions; the first chronological one is discarded as warm-up).
5. B14 against the reference run of the same pinned weights. `reference`
   runs the 200-item sizing pilot twice (flip rate sets 2,000 or 3,000
   items), then the main set twice: once as the reference, once as this
   deployment. `compare` runs the main set once against a reference file.
6. Records (console contract, one per configuration, model_revision in each)
   and a sidecar with session id, date, node id and the conditions fields,
   model_revision among them, plus the raw sounding traces.

--dry-run drives the same path against a mock endpoint with a one-cell grid
and 20 B14 items, tolerates an undetectable identity, and writes under
<out>/dry-run/ with every record labeled mock. Nothing from a dry run is a
measurement.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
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
SWEEP_KEPT_REPS = 10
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


# ------------------------------------------------------------------- B14

def _run_b14_items(base_url, model_id, ids, rows, shots, api_key, workers):
    def one(i):
        row = rows[i]
        raw = complete_once(base_url, model_id,
                            quality.build_prompt(row, shots[row["subject"]]), api_key)
        return i, raw
    with ThreadPoolExecutor(max_workers=workers) as ex:
        raws = dict(ex.map(one, ids))
    scored = quality.score_outputs(raws, rows)
    return {i: scored[i]["correct"] for i in ids}, raws


def run_b14(a, out_dir: Path, model_rev: str) -> dict:
    items = quality.load_items()
    rows = quality.index_rows(_jsonl(Path(a.mmlu_dir) / "test.jsonl"))
    shots = quality.dev_shots(_jsonl(Path(a.mmlu_dir) / "dev.jsonl"))
    missing = [i for i in items["main"] + items["pilot"] if i not in rows]
    if missing:
        raise Refused(f"{len(missing)} registered B14 items are absent from "
                      f"{a.mmlu_dir}/test.jsonl; export with python -m bench.mmlu_export")
    go = lambda ids: _run_b14_items(a.base_url, a.model_id, ids, rows, shots,  # noqa: E731
                                    a.api_key, a.b14_workers)
    pilot_ids = items["pilot"][: a.b14_limit] if a.b14_limit else items["pilot"]
    main_ids = items["main"]
    evaluated_by = f"sounding ranked_session, session {a.session_id}"
    if a.b14 == "reference":
        p1, _ = go(pilot_ids)
        p2, _ = go(pilot_ids)
        flip = quality.flip_rate(p1, p2)
        n = quality.item_count_for_flip_rate(flip)
        ref_doc = {"model_id": a.model_id, "model_revision": model_rev,
                   "session_id": a.session_id, "items_sha256": items["sha256"],
                   "pilot_items": len(pilot_ids), "pilot_flip_rate": flip,
                   "item_count": n}
        if n is None:
            ref_doc["status"] = "not offered: pilot flip rate above 15%"
            (out_dir / "b14_reference.json").write_text(json.dumps(ref_doc, indent=1) + "\n")
            return quality.quality_eval(None, evaluated_by=evaluated_by,
                                        items_sha256=items["sha256"], reference_run=None) | {
                "status": ref_doc["status"]}
        ids = main_ids[: a.b14_limit or n]
        ref, ref_raw = go(ids)
        dep, _ = go(ids)
        ref_doc.update(status="reference", answers=ref, raw=ref_raw)
        (out_dir / "b14_reference.json").write_text(json.dumps(ref_doc, indent=1) + "\n")
        reference_name = f"{a.session_id}/b14_reference.json"
    else:
        ref_doc = json.loads(Path(a.b14_reference).read_text())
        if ref_doc.get("model_revision") != model_rev:
            raise Refused(f"B14 reference revision {ref_doc.get('model_revision')} != "
                          f"served revision {model_rev}")
        if ref_doc.get("items_sha256") != items["sha256"]:
            raise Refused("B14 reference was drawn from a different item list")
        if ref_doc.get("status") != "reference":
            raise Refused(f"B14 reference is not usable: {ref_doc.get('status')}")
        ref = ref_doc["answers"]
        ids = list(ref)
        dep, _ = go(ids)
        reference_name = f"{ref_doc['session_id']}/b14_reference.json"
    result = quality.paired_drop(ref, dep)
    (out_dir / "b14_deployment.json").write_text(json.dumps(
        {"session_id": a.session_id, "answers": dep, "result": result}, indent=1) + "\n")
    return quality.quality_eval(result, evaluated_by=evaluated_by,
                                items_sha256=items["sha256"], reference_run=reference_name)


# ----------------------------------------------------------------- session

def _jsonl(path: Path) -> list:
    # Split on "\n" only: MMLU text holds U+2028 and other characters that
    # str.splitlines() treats as line ends, which cuts a JSON line in two.
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_session(a) -> Path:
    if a.model_id != PINNED_MODEL_ID or a.model_revision != PINNED_REVISION:
        raise Refused(f"ranked sessions are pinned to {PINNED_MODEL_ID}@{PINNED_REVISION}; "
                      f"got {a.model_id}@{a.model_revision}")
    if a.b14 == "compare" and not a.b14_reference:
        raise Refused("--b14 compare needs --b14-reference")
    ident = verify_identity(a.silicon, a.base_url, a.dry_run)
    rev = verify_model_revision(a.base_url, a.model_id, a.model_revision, a.api_key)
    reported_stack = serving_stack_version(a.base_url, a.api_key)
    if a.serving_stack and reported_stack and a.serving_stack != reported_stack:
        raise Refused(f"--serving-stack {a.serving_stack} but the server reports "
                      f"{reported_stack}")
    stack = reported_stack or a.serving_stack
    if not stack:
        raise Refused("serving-stack version unknown: the server has no /version and "
                      "--serving-stack was not given")
    cached, _, _ = sounding.probe_prefix_caching(a.base_url, a.model_id, a.api_key)

    root = Path(a.out) / ("dry-run" if a.dry_run else "")
    out_dir = root / a.cell / a.session_id
    if out_dir.exists() and any(out_dir.iterdir()):
        raise Refused(f"{out_dir} already holds a session; session ids are never reused")
    out_dir.mkdir(parents=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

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
    if a.dry_run:
        traces = [t.__class__(**{**t.__dict__, "source": "mock",
                                 "silicon_provenance": "mock"}) for t in traces]
    trace_path = out_dir / "traces.jsonl"
    sounding.save_jsonl(traces, str(trace_path))

    quality_block = None
    if a.b14 != "skip":
        if a.dry_run:
            a.b14_limit = a.b14_limit or 20
        quality_block = run_b14(a, out_dir, rev["model_revision"])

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
        rec.update(cell=a.cell, session_id=a.session_id, reps=reps,
                   source="mock" if a.dry_run else "measured")
        records.append(rec)
    rec_path = out_dir / "records.jsonl"
    rec_path.write_text("".join(json.dumps(r) + "\n" for r in records))

    from bench.drift import conditions_hash
    sidecar = {
        "session_id": a.session_id, "date": started[:10], "node_id": a.node_id,
        "cell": a.cell, "family": a.family, "dry_run": a.dry_run,
        "conditions": conditions, "conditions_hash": conditions_hash(conditions),
        # Observed on the box, not set by the operator: they can differ between
        # pods with identical conditions, so they stay out of the hash.
        "observed": {"silicon_raw": ident["raw"], "served_root": rev["root"],
                     "prefix_caching_probe": cached},
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": {"traces.jsonl": _sha(trace_path), "records.jsonl": _sha(rec_path)},
        "quality_eval": quality_block,
        "registrations": ["registrations/B14_QUALITY_FLOOR.md",
                          "registrations/B17_DRIFT.md"],
    }
    (out_dir / "session.json").write_text(json.dumps(sidecar, indent=1) + "\n")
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
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--api-key", default=os.environ.get("BERTH_API_KEY"))
    p.add_argument("--session-id", required=True)
    p.add_argument("--node-id", required=True, help="provider node or host id")
    p.add_argument("--launch-command", required=True,
                   help="the exact server launch line, recorded in the conditions")
    p.add_argument("--serving-stack", help="e.g. vllm==0.x.y, checked against /version")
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
    if a.b14 != "skip" and not a.mmlu_dir:
        parser().error("--mmlu-dir is required unless --b14 skip")
    try:
        run_session(a)
    except Refused as r:
        print(f"REFUSED: {r}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
