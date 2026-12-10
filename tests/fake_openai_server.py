#!/usr/bin/env python3
"""In-process fake OpenAI-compatible upstream (stands in for llama-server / the 3090).

Endpoints: GET /health, GET /v1/models, POST /v1/chat/completions (SSE when the body has
"stream": true, else JSON). Every response echoes the received Authorization header in
X-Echo-Auth and the request body length in X-Echo-Len.

Knobs live in the mutable dict app["cfg"] (tests may change them while the server runs):
  chunks, delay      number of SSE data events and the pause before each
  drop_after         close the connection after this many events (no [DONE])
  gate               asyncio.Event | None: after the first event, wait for it to be set
  usage              emit a final usage chunk when the request sets
                     stream_options.include_usage (default True)
  hold               asyncio.Event | None: before answering anything, wait for it to be set
                     (a backend that has gone silent)
A request header "X-Fake-Status: <code>" makes any endpoint answer <code> with a JSON
OpenAI-style error body. app["hits"] is a list with one entry per request received
(its length is the request count).

Runnable: python tests/fake_openai_server.py --port N
"""
from __future__ import annotations

import argparse
import asyncio
import json
import warnings

from aiohttp import web

BODY = web.RequestKey("body", bytes)


def _echo(request: web.Request, body: bytes) -> dict[str, str]:
    return {"X-Echo-Auth": request.headers.get("Authorization", ""),
            "X-Echo-Len": str(len(body))}


def make_fake_app(chunks: int = 5, delay: float = 0.05,
                  drop_after: int | None = None, usage: bool = True) -> web.Application:
    app = web.Application(client_max_size=512 * 1024 * 1024)
    cfg = {"chunks": chunks, "delay": delay, "drop_after": drop_after, "gate": None,
           "hold": None, "usage": usage}
    hits: list[str] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # plain string keys are part of the interface
        app["cfg"] = cfg
        app["hits"] = hits

    @web.middleware
    async def common(request: web.Request, handler):
        hits.append(f"{request.method} {request.path_qs}")
        body = await request.read()
        if cfg["hold"] is not None:
            await cfg["hold"].wait()
        fake = request.headers.get("X-Fake-Status")
        if fake:
            code = int(fake)
            return web.json_response(
                {"error": {"message": f"fake upstream error {code}", "type": "fake",
                           "code": code}},
                status=code, headers=_echo(request, body))
        request[BODY] = body
        return await handler(request)

    app.middlewares.append(common)

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"}, headers=_echo(request, request[BODY]))

    async def models(request: web.Request) -> web.Response:
        return web.json_response(
            {"object": "list", "data": [{"id": "fake-model", "object": "model"}]},
            headers=_echo(request, request[BODY]))

    async def chat(request: web.Request) -> web.StreamResponse:
        body = request[BODY]
        try:
            req = json.loads(body or b"{}")
            stream = bool(req.get("stream"))
            want_usage = bool((req.get("stream_options") or {}).get("include_usage"))
        except (ValueError, AttributeError):
            stream, want_usage = False, False
        if not stream:
            return web.json_response(
                {"id": "fake", "object": "chat.completion",
                 "choices": [{"index": 0, "finish_reason": "stop",
                              "message": {"role": "assistant", "content": "hello"}}]},
                headers=_echo(request, body))

        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                           "Cache-Control": "no-cache", **_echo(request, body)})
        await resp.prepare(request)
        for i in range(cfg["chunks"]):
            if cfg["drop_after"] is not None and i >= cfg["drop_after"]:
                request.transport.close()  # abrupt drop mid-stream
                return resp
            if i == 1 and cfg["gate"] is not None:
                await cfg["gate"].wait()
            await asyncio.sleep(cfg["delay"])
            event = {"id": "fake", "object": "chat.completion.chunk",
                     "choices": [{"index": 0, "delta": {"content": f"tok{i}"}}]}
            await resp.write(f"data: {json.dumps(event)}\n\n".encode())
        if want_usage and cfg["usage"]:
            event = {"id": "fake", "object": "chat.completion.chunk", "choices": [],
                     "usage": {"prompt_tokens": 7, "completion_tokens": cfg["chunks"],
                               "total_tokens": 7 + cfg["chunks"]}}
            await resp.write(f"data: {json.dumps(event)}\n\n".encode())
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp

    app.router.add_get("/health", health)
    app.router.add_get("/v1/models", models)
    app.router.add_post("/v1/chat/completions", chat)
    return app


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--chunks", type=int, default=5)
    ap.add_argument("--delay", type=float, default=0.05)
    args = ap.parse_args()
    web.run_app(make_fake_app(args.chunks, args.delay), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
