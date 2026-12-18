"""A minimal OpenAI-compatible server for harness tests. Never a measurement."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockServer:
    def __init__(self, model_id, root, version="0.0.0-mock", extra_fields=None):
        self.model_id, self.root, self.version = model_id, root, version
        self.extra = extra_fields or {}
        self.completions = 0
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
                    letter = "ABCD"[len(req["prompt"]) % 4]
                    self._json(200, {"choices": [{"text": " " + letter}]})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                k = int(req.get("max_tokens", 2))
                for i in range(k):
                    time.sleep(0.0004)
                    chunk = {"choices": [{"text": "x"}],
                             "usage": {"prompt_tokens": 512, "completion_tokens": i + 1}}
                    self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://localhost:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
