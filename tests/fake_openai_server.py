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
  api_key            str | None: when set, any request without "Authorization: Bearer <key>"
                     gets 401 (default None: open)
  tools              bool: answer tool-aware requests like a model would (default False).
                     A "tools" request returns tool call(s) (get_weather: two parallel calls
                     when "parallel" is true, else one; other tools: one call with
                     {"city": "Paris"}); once the last message is a tool result, it answers
                     "It is <result>." Streams send the call as split argument deltas.
  parallel           bool: see tools (default True)
  reasoning          bool: add a non-empty reasoning_content to non-stream replies
  prompt_tokens      int | None: usage.prompt_tokens in non-stream replies (default 7);
                     None: non-stream replies carry no usage object
  stream_prompt_tokens  int: usage.prompt_tokens in the streamed usage chunk (default 7)
  serialize          bool: answer one chat request at a time; others queue behind a lock
                     held for the whole response (a one-slot server). Default False
  request_cfg        callable(parsed request body) -> dict | None: per-request overrides
                     of these knobs (e.g. a slower "delay" for a long prompt). Default None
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
           "hold": None, "usage": usage, "api_key": None, "tools": False,
           "parallel": True, "reasoning": False, "prompt_tokens": 7,
           "stream_prompt_tokens": 7, "serialize": False, "request_cfg": None}
    one_slot = asyncio.Lock()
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
        if cfg["api_key"] is not None and (
                request.headers.get("Authorization") != f"Bearer {cfg['api_key']}"):
            return web.json_response({"error": {"message": "unauthorized", "code": 401}},
                                     status=401, headers=_echo(request, body))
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

    def _calls(req: dict) -> list[dict]:
        name = req["tools"][0]["function"]["name"]
        cities = ["Paris", "Tokyo"] if name == "get_weather" and cfg["parallel"] else ["Paris"]
        return [{"id": f"call_{i}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps({"city": c})}}
                for i, c in enumerate(cities)]

    async def chat(request: web.Request) -> web.StreamResponse:
        if not cfg["serialize"]:
            return await _chat(request)
        async with one_slot:
            return await _chat(request)

    async def _chat(request: web.Request) -> web.StreamResponse:
        body = request[BODY]
        req: dict = {}
        try:
            req = json.loads(body or b"{}")
            stream = bool(req.get("stream"))
            want_usage = bool((req.get("stream_options") or {}).get("include_usage"))
        except (ValueError, AttributeError):
            stream, want_usage = False, False
        c = dict(cfg)
        if cfg["request_cfg"] is not None and isinstance(req, dict):
            c.update(cfg["request_cfg"](req) or {})
        smart = cfg["tools"] and isinstance(req, dict) and req.get("tools")
        msgs = (req.get("messages") or []) if isinstance(req, dict) else []
        if smart and stream and not (msgs and msgs[-1].get("role") == "tool"):
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                               **_echo(request, body)})
            await resp.prepare(request)
            call = _calls(req)[0]
            args = call["function"]["arguments"]
            pieces = [args[:4], args[4:9], args[9:]]
            deltas = [{"tool_calls": [{"index": 0, "id": call["id"], "type": "function",
                                       "function": {"name": call["function"]["name"],
                                                    "arguments": ""}}]}]
            deltas += [{"tool_calls": [{"index": 0, "function": {"arguments": p}}]}
                       for p in pieces]
            for d in deltas:
                ev = {"id": "fake", "object": "chat.completion.chunk",
                      "choices": [{"index": 0, "delta": d}]}
                await resp.write(f"data: {json.dumps(ev)}\n\n".encode())
            await resp.write(b"data: [DONE]\n\n")
            await resp.write_eof()
            return resp
        if not stream:
            message: dict = {"role": "assistant", "content": "hello"}
            finish = "stop"
            if smart and msgs and msgs[-1].get("role") == "tool":
                message["content"] = f"It is {msgs[-1].get('content')}."
            elif smart:
                message = {"role": "assistant", "content": None, "tool_calls": _calls(req)}
                finish = "tool_calls"
            if cfg["reasoning"]:
                message["reasoning_content"] = "let me think"
            reply = {"id": "fake", "object": "chat.completion",
                     "choices": [{"index": 0, "finish_reason": finish, "message": message}]}
            if cfg["prompt_tokens"] is not None:
                reply["usage"] = {"prompt_tokens": cfg["prompt_tokens"], "completion_tokens": 1,
                                  "total_tokens": cfg["prompt_tokens"] + 1}
            return web.json_response(reply, headers=_echo(request, body))

        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                           "Cache-Control": "no-cache", **_echo(request, body)})
        await resp.prepare(request)
        for i in range(c["chunks"]):
            if c["drop_after"] is not None and i >= c["drop_after"]:
                request.transport.close()  # abrupt drop mid-stream
                return resp
            if i == 1 and c["gate"] is not None:
                await c["gate"].wait()
            await asyncio.sleep(c["delay"])
            event = {"id": "fake", "object": "chat.completion.chunk",
                     "choices": [{"index": 0, "delta": {"content": f"tok{i}"}}]}
            await resp.write(f"data: {json.dumps(event)}\n\n".encode())
        if want_usage and c["usage"]:
            pt = c["stream_prompt_tokens"]
            event = {"id": "fake", "object": "chat.completion.chunk", "choices": [],
                     "usage": {"prompt_tokens": pt, "completion_tokens": c["chunks"],
                               "total_tokens": pt + c["chunks"]}}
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
