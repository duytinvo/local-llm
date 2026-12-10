#!/usr/bin/env python3
"""Minimal llama-server stand-in for serve.sh tests (no GPU).

Env: FAKE_LOAD_DELAY (seconds before /health answers, default 0.3),
     FAKE_OOM=1 (print a CUDA OOM error and exit 1 without serving),
     FAKE_DIE_AFTER (seconds after serving starts to crash with exit 1).
First SIGTERM/SIGINT -> clean shutdown (exit 0); second -> exit 1.
"""
import http.server
import os
import signal
import sys
import threading
import time


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1])
    print("fake llama-server: loading model", flush=True)
    if os.environ.get("FAKE_OOM") == "1":
        print("CUDA error: out of memory", flush=True)
        sys.exit(1)

    signals = [0]

    def on_signal(signo, _frame):
        signals[0] += 1
        if signals[0] > 1:
            print("Received second interrupt, terminating immediately.", flush=True)
            os._exit(1)
        print("fake llama-server: shutting down", flush=True)

        def stop():
            time.sleep(0.2)
            print("fake llama-server: bye", flush=True)
            os._exit(0)

        threading.Thread(target=stop, daemon=True).start()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    time.sleep(float(os.environ.get("FAKE_LOAD_DELAY", "0.3")))

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code = 200 if self.path == "/health" else 404
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *args):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", port), Handler)
    print(f"fake llama-server: listening on 127.0.0.1:{port}", flush=True)
    die_after = os.environ.get("FAKE_DIE_AFTER")
    if die_after:
        def die():
            print("fake llama-server: crashing", flush=True)
            os._exit(1)

        timer = threading.Timer(float(die_after), die)
        timer.daemon = True
        timer.start()
    httpd.serve_forever()


if __name__ == "__main__":
    main()
