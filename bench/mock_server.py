"""Mocks for the harness. Nothing produced here is a measurement.

Two mocks live here so that bench/sounding.py, the instrument, never imports
the estimator (M2 ground rule; tests/test_m2_import_rule.py):

1. The analytical mock sweep: timings from berth's estimate plus 5%
   lognormal noise. It validates the pipeline (sweep -> JSONL -> calibrate),
   not the model.

       python -m bench.mock_server sweep --silicon h100-sxm --model llama3-8b --out t.jsonl

2. A mock OpenAI-compatible endpoint for dry runs of bench/ranked_session.py.
   It reports a model id and a loaded path (`root`) on /v1/models, a version
   on /version, streams completions, and answers one-token B14 prompts from an
   optional answer key at a fixed accuracy.

       python -m bench.mock_server serve --model-id NousResearch/Meta-Llama-3-8B \\
           --root /hf/.../snapshots/<revision> --port 8000
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

# ------------------------------------------------------- analytical mock sweep


def measure_cell_mock(silicon, model_name, batch, prompt, output, rng):
    """Analytical truth + 5% lognormal noise: validates the pipeline, not the model."""
    from berth.estimate import estimate
    from berth.silicon import FLEET
    from berth.workload import MODELS, WorkloadSpec, profile
    hw = FLEET[silicon]
    sig = profile(WorkloadSpec(model=MODELS[model_name], target_batch=batch,
                               avg_prompt_tokens=prompt, avg_output_tokens=output))
    e = estimate(sig, hw, hw.base_price_hr)
    if not e.feasible:
        return None

    def n():
        return math.exp(rng.gauss(0.0, 0.05))
    return e.ttft_ms * n(), e.tpot_ms * n()


def mock_args(silicon, model, seed=0, grid=None):
    """Arguments for sounding.run_sweep in mock mode."""
    from bench.sounding import DEFAULT_GRID
    return SimpleNamespace(mock=True, mock_measure=measure_cell_mock, silicon=silicon,
                           model=model, seed=seed, grid=grid or DEFAULT_GRID,
                           base_url=None, model_id=None)


# ------------------------------------------------------------ mock endpoint

def _answer_table(key_rows, model_id: str, accuracy: float) -> dict:
    """question -> letter. Exactly round(accuracy * N) of the key's rows are
    answered correctly, chosen by a hash order that does not depend on the
    model, so a less accurate model's correct set is a subset of a more
    accurate one's. Deterministic: identical runs never flip."""
    rows = sorted(key_rows, key=lambda r: hashlib.sha256(r["question"].encode()).hexdigest())
    k = round(accuracy * len(rows))
    out = {}
    for i, r in enumerate(rows):
        right = "ABCD"[r["answer"]]
        out[r["question"].strip()] = right if i < k else "ABCD"[(r["answer"] + 1) % 4]
    return out


class MockServer:
    """In-process mock endpoint. Binds 127.0.0.1; port 0 picks a free port."""

    def __init__(self, model_id, root, version="0.0.0-mock", extra_fields=None,
                 port=0, answer_key=None, accuracy=1.0):
        self.model_id, self.root, self.version = model_id, root, version
        self.extra = extra_fields or {}
        self.completions = 0
        self.answers = _answer_table(answer_key or [], model_id, accuracy)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path == "/v1/models":
                    entry = {"id": outer.model_id, "object": "model", "root": outer.root,
                             **outer.extra}
                    self._json(200, {"object": "list", "data": [entry]})
                elif self.path == "/version" and outer.version:
                    self._json(200, {"version": outer.version})
                else:
                    self._json(404, {})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n))
                outer.completions += 1
                if not req.get("stream"):
                    self._json(200, {"choices": [{"text": " " + outer._answer(req["prompt"])}]})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for i in range(int(req.get("max_tokens", 2))):
                    time.sleep(0.0004)
                    chunk = {"choices": [{"text": "x"}],
                             "usage": {"prompt_tokens": 512, "completion_tokens": i + 1}}
                    self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.httpd.server_address[1]
        self.url = f"http://localhost:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def _answer(self, prompt: str) -> str:
        final = prompt.rsplit("\n\n", 1)[-1]
        question = final.rsplit("\nA. ", 1)[0].strip()
        return self.answers.get(question, "ABCD"[len(prompt) % 4])

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sweep", help="analytical mock sweep to JSONL")
    s.add_argument("--silicon", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", default="traces.jsonl")
    v = sub.add_parser("serve", help="mock OpenAI-compatible endpoint")
    v.add_argument("--model-id", required=True)
    v.add_argument("--root", required=True)
    v.add_argument("--port", type=int, default=8000)
    v.add_argument("--version", default="0.0.0-mock")
    v.add_argument("--answer-key", help="JSONL rows (question, answer) to answer from")
    v.add_argument("--accuracy", type=float, default=1.0)
    a = p.parse_args(argv)
    if a.cmd == "sweep":
        from bench.sounding import run_sweep, save_jsonl
        traces = run_sweep(mock_args(a.silicon, a.model, a.seed))
        save_jsonl(traces, a.out)
        print(f"wrote {len(traces)} mock traces -> {a.out}")
        return
    key = None
    if a.answer_key:
        with open(a.answer_key, encoding="utf-8") as f:
            key = [json.loads(x) for x in f.read().split("\n") if x.strip()]
    srv = MockServer(a.model_id, a.root, version=a.version, port=a.port,
                     answer_key=key, accuracy=a.accuracy)
    print(srv.url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.close()


if __name__ == "__main__":
    main()
