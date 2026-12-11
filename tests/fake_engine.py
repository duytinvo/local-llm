#!/usr/bin/env python3
"""Stub engines for engine_compare tests: fake_openai_server's app (tool-aware) on 127.0.0.1,
plus what engine_compare reads from each engine. No GPU, no model.

  fake_engine.py llama PORT        llama-server's "initializing, n_slots = ..." log line
                                   (n_slots: LLM_PARALLEL, else 4; n_ctx_slot: FAKE_SLOT_CTX;
                                   kv_unified: FAKE_KV_UNIFIED, default true), then serves
  fake_engine.py strata PORT       /health {"status": "ok", "loaded": true,
                                   "max_context": FAKE_MAX_CONTEXT}
  fake_engine.py ollama-serve      port from OLLAMA_HOST; /api/version, /api/create,
                                   /api/generate (the load), /api/ps, /v1/models
                                   ("<name>:latest" for each created model)
  fake_engine.py ollama-cli ARGS   create NAME -f FILE | stop NAME | --version (talks to the
                                   serve stub at OLLAMA_HOST, like the real CLI)
Env: FAKE_EVENTS (a file: one line per event: start/exit of servers, CLI calls, with the env
     the test checks), FAKE_ARCH_FAIL=1 (the Ollama load fails: unknown model architecture),
     FAKE_PROMPT_TOKENS (usage.prompt_tokens for streamed and plain replies, default 7).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp import web  # noqa: E402
from fake_openai_server import make_fake_app  # noqa: E402


def event(line: str) -> None:
    path = os.environ.get("FAKE_EVENTS")
    if path:
        with open(path, "a") as f:
            f.write(line + "\n")


def _app(handlers: dict) -> web.Application:
    app = make_fake_app()
    pt = int(os.environ.get("FAKE_PROMPT_TOKENS", "7"))
    app["cfg"].update(tools=True, prompt_tokens=pt, stream_prompt_tokens=pt)

    @web.middleware
    async def extra(request: web.Request, handler):
        h = handlers.get((request.method, request.path))
        return await h(request) if h else await handler(request)

    app.middlewares.insert(0, extra)
    return app


def serve(kind: str, port: int) -> None:
    handlers: dict = {}
    if kind == "llama":
        slot = int(os.environ.get("FAKE_SLOT_CTX", "131072"))
        n = int(os.environ.get("LLM_PARALLEL") or 4)  # llama-server picks 4 slots without -np
        unified = os.environ.get("FAKE_KV_UNIFIED", "true")
        # the format of llama.cpp f7c9e791e (logs/engine-compare/llama.cpp-max.log)
        print(f"0.19.141.604 I srv    load_model: initializing, n_slots = {n}, "
              f"n_ctx_slot = {slot}, kv_unified = '{unified}'", flush=True)
        event(f"start llama {port} parallel={os.environ.get('LLM_PARALLEL', '')}")
    elif kind == "strata":
        async def health(request):
            return web.json_response({"status": "ok", "loaded": True, "max_context":
                                      int(os.environ.get("FAKE_MAX_CONTEXT", "196608"))})
        handlers[("GET", "/health")] = health
        event(f"start strata {port}")
    else:  # ollama-serve
        models: dict[str, int] = {}

        async def version(request):
            return web.json_response({"version": "0.0.fake"})

        async def create(request):
            body = await request.json()
            ctx = next((int(l.split()[-1]) for l in body["modelfile"].splitlines()
                        if l.startswith("PARAMETER num_ctx")), 0)
            models[body["model"]] = ctx
            return web.json_response({"status": "success"})

        async def generate(request):
            body = await request.json()
            if os.environ.get("FAKE_ARCH_FAIL") == "1":
                return web.json_response(
                    {"error": "llama runner process has terminated: error loading model: "
                              "unknown model architecture: 'qwen4'"}, status=500)
            if body["model"].split(":")[0] not in models:
                return web.json_response({"error": "model not found"}, status=404)
            return web.json_response({"model": body["model"], "response": "", "done": True})

        async def ps(request):
            return web.json_response({"models": [
                {"name": f"{m}:latest", "size": 20_000_000_000,
                 "size_vram": 18_000_000_000, "context_length": c} for m, c in models.items()]})

        async def v1_models(request):
            return web.json_response({"object": "list", "data": [
                {"id": f"{m}:latest", "object": "model"} for m in models]})

        handlers.update({("GET", "/api/version"): version, ("POST", "/api/create"): create,
                         ("POST", "/api/generate"): generate, ("GET", "/api/ps"): ps,
                         ("GET", "/v1/models"): v1_models})
        keys = ["OLLAMA_HOST", "OLLAMA_NUM_PARALLEL", "OLLAMA_FLASH_ATTENTION",
                "OLLAMA_KV_CACHE_TYPE", "OLLAMA_MODELS", "OLLAMA_CONTEXT_LENGTH",
                "OLLAMA_KEEP_ALIVE"]
        event(f"start ollama {port} " + " ".join(f"{k}={os.environ.get(k, '')}" for k in keys))
    web.run_app(_app(handlers), host="127.0.0.1", port=port, print=None)
    event(f"exit {kind} {port}")


def _ollama_post(path: str, body: dict) -> dict:
    req = urllib.request.Request(f"http://{os.environ['OLLAMA_HOST']}{path}",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def cli(args: list[str]) -> int:
    if args[:1] == ["--version"]:
        print("ollama version is 0.0.fake")
        return 0
    if args[:1] == ["create"]:
        name, path = args[1], args[args.index("-f") + 1]
        event(f"create {name}")
        _ollama_post("/api/create", {"model": name, "modelfile": Path(path).read_text()})
        print("success")
        return 0
    if args[:1] == ["stop"]:
        event(f"stop {args[1]}")
        return 0
    print(f"fake ollama: unknown command {args}", file=sys.stderr)
    return 2


def main() -> int:
    kind = sys.argv[1]
    if kind == "ollama-cli":
        return cli(sys.argv[2:])
    if kind == "ollama-serve":
        port = int(os.environ["OLLAMA_HOST"].rsplit(":", 1)[1])
    else:
        port = int(sys.argv[2])
    serve(kind, port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
