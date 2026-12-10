#!/usr/bin/env python3
"""Minimal Strata stand-in for router tests (no GPU, no model).

argv: serve --profile P --host H --port N
Env: FAKE_STRATA_LOAD_S (seconds /health reports {"loaded": false}, default 0.3),
     FAKE_STRATA_MODE: ok (default) | crash (exit 1 before serving) |
                       never (never loaded) | die_after (exit 1 FAKE_STRATA_DIE_S s after loaded),
     FAKE_STRATA_STUBBORN_CHILD=1 (the child ignores SIGTERM),
     FAKE_STRATA_CHILD_PID_FILE (write the child's pid there),
     FAKE_STRATA_ENV_FILE (write STRATA_API_KEY's value there; test-only, under tmp_path).
Spawns one child that sleeps in the same process group, like an engine worker.
SIGTERM -> exit 0; the child is left to the router's group kill.
"""
import http.server
import json
import os
import signal
import subprocess
import sys
import threading
import time


def main():
    args = sys.argv[1:]
    assert args[:2] == ["serve", "--profile"], args
    host = args[args.index("--host") + 1]
    port = int(args[args.index("--port") + 1])
    mode = os.environ.get("FAKE_STRATA_MODE", "ok")
    load_s = float(os.environ.get("FAKE_STRATA_LOAD_S", "0.3"))

    code = "import time; time.sleep(3600)"
    if os.environ.get("FAKE_STRATA_STUBBORN_CHILD") == "1":
        code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(3600)"
    child = subprocess.Popen([sys.executable, "-c", code])
    pid_file = os.environ.get("FAKE_STRATA_CHILD_PID_FILE")
    if pid_file:
        with open(pid_file, "w") as f:
            f.write(f"{child.pid}\n")

    env_file = os.environ.get("FAKE_STRATA_ENV_FILE")
    if env_file:
        with open(env_file, "w") as f:
            f.write(os.environ.get("STRATA_API_KEY", ""))

    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    print("fake strata: loading", flush=True)
    if mode == "crash":
        print("fake strata: engine failed to load", flush=True)
        sys.exit(1)

    loaded_at = time.monotonic() + load_s

    class Handler(http.server.BaseHTTPRequestHandler):
        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/health":
                return self._json(404, {"error": "not found"})
            loaded = mode != "never" and time.monotonic() >= loaded_at
            self._json(200, {"loaded": loaded})

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self._json(404, {"error": "not found"})
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._json(200, {
                "id": "chatcmpl-fake", "object": "chat.completion", "model": "fake-strata",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "hello from strata"}}],
            })

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer((host, port), Handler)
    print(f"fake strata: listening on {host}:{port}", flush=True)
    if mode == "die_after":
        def die():
            print("fake strata: crashing", flush=True)
            os._exit(1)

        timer = threading.Timer(load_s + float(os.environ.get("FAKE_STRATA_DIE_S", "0.3")), die)
        timer.daemon = True
        timer.start()
    httpd.serve_forever()


if __name__ == "__main__":
    main()
