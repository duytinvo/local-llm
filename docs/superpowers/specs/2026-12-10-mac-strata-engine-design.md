# Mac router: Strata as the local engine — Design

Date: 2026-12-10. Builds on sub-project 1b (`2026-12-09-mac-router-design.md`). Not 1c
(Strata on the 3090), which stays separate.

## Intent

When the 3090 is unreachable, the Mac router serves requests locally. Today that local
engine is llama-server. On the Mac the user mostly sends **long documents and coding**, with
nothing else heavy running. PR #7 measured Strata 0.1.77 (Metal) against our llama.cpp
`long` preset on the same `UD-Q4_K_XL` files on the M5 Max 64 GB:

| workload | Strata decode tok/s | llama.cpp decode tok/s | Strata TTFT | llama.cpp TTFT |
|---|---|---|---|---|
| code | 110.8 | 101.6 | 0.14 s | 0.13 s |
| prose | 107.9 | 87.0 | 0.23 s | 0.13 s |
| tool | 179.1 | 149.6 | 0.19 s | 0.18 s |
| long32k | 127.9 | 99.9 | 9.2 s | 21.6 s |
| long100k | 120.4 | 85.7 | 30.0 s | 79.3 s |

So Strata becomes the default local engine, and llama.cpp stays as an automatic safety
net, because Strata is young and changes almost daily, and the Mac is the fallback for when
the 3090 is already gone.

## Goals

- `LOCAL_ENGINE=strata` (default) or `llama.cpp` in `config/router.env`.
- With `strata`, the router starts `strata serve` on demand, exactly where it starts
  llama-server today: same single-flight start, leases, idle stop, drain-and-stop, flapping
  protection, shutdown and orphan cleanup.
- If Strata fails to become ready, or exits on its own after becoming ready, the router
  falls back to llama-server (for the requests waiting on that start, if there are any).
  It stays on llama.cpp until the router restarts.
- `/router/status` shows the configured engine, the engine in use, and why it fell back.
- Pictures (vision) work with Strata, as they do with llama.cpp today.
- `setup_mac.sh` installs Strata and prepares its model data from our existing files.

## Non-goals

- Strata on the 3090 (1c).
- A Strata tuner, or new presets. The existing `fast`/`long`/`max` presets are reused.
- Choosing the engine per request (e.g. Strata only for long documents).
- Automatic Strata updates.

## Anti-goals (failure even if it "works")

- Losing local serving because a Strata update or a bad Strata start broke it.
- The API key on a command line, in a log, or in a file the router writes.
- Strata listening on anything but `127.0.0.1`.
- Two engines loaded at once (56 + 26 GiB does not fit in 64 GB).
- Every new request paying for another failed Strata load after Strata has already failed.

## Constraints

- Memory: Strata held ~56 GiB resident and pushed 3.4 GB into swap during the bench at
  `long` (128K, pictures off); llama.cpp ~26 GiB. Measured again on 2026-12-10 at the default
  `max` (192K) **with pictures on**: a ~96K-token document still reached its first token in
  30.1 s, the same as at 128K. Free memory fell from 44% to 25% and swap grew from 0.4 to
  5.3 GB. That is acceptable with nothing else heavy running, which is the user's case, so
  `max` stays the default.
- Pictures: Strata reads them with its own `strata-vision` program, which ships in the Mac
  engine package, and **`mmproj-BF16.gguf`** in the model folder (902,822,144 B, SHA-256
  `db3ccef7…a70e`, pinned in Strata's `qwen4_family.py`). It does not use llama.cpp's
  `mmproj-F16.gguf`. `strata launch --model-path` does **not** download the file: without
  it, pictures stay off with only a warning. Verified: with the file in place, `/health`
  reports `"images": true`, and a test picture was described correctly in 1.2 s.
- Strata's process model: `strata serve --profile CONFIG.json --port N --host H` runs in the
  foreground. It is a Python server that spawns the Metal engine as a child. `strata serve`
  never installs or updates anything; only `strata update` and `strata launch` do.
- Strata's `/health` returns 200 **with `"loaded": false`** while the model loads. Ready means
  200 **and** `"loaded": true`. llama-server's `/health` stays as it is (200 only when ready).
- Key: `strata serve` reads it from `$STRATA_API_KEY` (or `--api-key`, never used). Our key is
  `~/.config/local-llm/key` (0600).
- Thinking off: Strata maps our clients' `chat_template_kwargs: {"enable_thinking": false}`
  to "off", so clients need no change.
- Strata's prepared data (bench run): `models/qwen4-35b-a3b/prepared/UD-Q4_K_XL/` (22 GB,
  git-ignored via `models/`) and `packs/qwen4-35b-a3b-ud-q4_k_xl/` (786 MB, git-ignored by
  PR #7).
- `setup_mac.sh` stays bash 3.2-compatible (CLAUDE.md).

## Approaches

- **A. Strata replaces llama-server, one setting chooses.** Simplest, but a broken Strata
  means no local serving until the setting is flipped by hand.
- **B. As A, plus automatic fallback to llama.cpp if Strata fails to start.** *Chosen by the
  user.* Small extra logic in the launcher; local serving survives a bad Strata.
- **C. Both engines, picked per request (Strata for long documents).** Rejected: both cannot
  be loaded at once, so every switch is a model reload, and Strata is faster at coding too.

## Design

### Configuration (`config/router.env`, overridable in `router.local.env` and the environment)

```
LOCAL_ENGINE=strata          # strata | llama.cpp
STRATA_BIN=                  # default ~/.local/bin/strata
STRATA_PROFILE=              # default config/strata.mac.json (see below)
STRATA_READY_TIMEOUT_S=300   # Strata's own ready timeout (LOCAL_READY_TIMEOUT_S stays llama.cpp's)
```

*Builder's call (from review):* Strata gets its own, longer ready timeout. The 30–40 s load
was measured with the files already in the page cache. A cold load after a reboot (22 GB of
prepared data, plus the PLE shard and the picture model) is unmeasured. A timeout switches
to llama.cpp for the rest of the session, so a too-short timeout on the first request after
a reboot would lose Strata for the very case it was chosen for.

`RouterConfig` gains `local_engine`, `strata_bin`, `strata_profile`. An unknown
`LOCAL_ENGINE` is a startup error, like an unknown preset.

### The Strata profile (`config/strata.mac.json`, git-ignored)

The run config `strata serve` reads. It is **generated**, not hand-written:

- `setup_mac.sh` runs Strata's own preparation once, non-interactively, using our files in
  place (the same command as the bench, with an absolute `--model-path`, `--vision gpu`, and
  `--no-api-key`), then stops the server it starts.
- A small generator (Python, in `router/strata.py`) copies the run config that preparation
  wrote, and then:
  - removes `api_key` (and any other key-like field);
  - sets `host` to `127.0.0.1`;
  - removes `port` (the router passes `--port LOCAL_PORT`);
  - leaves `--max-context` to be set per preset at start (below).
- It writes the result with mode 0600 and checks that every file path in it exists.
- Setup also deletes the plain-text key that the bench's `strata launch` left in
  `~/.local/state/strata/launch/ud-q4_k_xl-128k.json` (or the whole file).

### Starting Strata (`router/strata.py` + `router/local_server.py`)

The command for preset P:

```
strata serve --profile <per-start copy of the profile, with --max-context = P.ctx>
             --host 127.0.0.1 --port LOCAL_PORT
env: STRATA_API_KEY=<key read from the key file>
```

- **Context.** `fast`/`long`/`max` keep their `*_CTX` (32K/128K/192K) and set Strata's
  `--max-context`. Strata's KV cache is small (about 2 GB at 192K in int8), so `max` stays the
  default. Strata ignores `*_KV`, `*_MTP_N` and `ENGRAM` (it keeps its own MTP `--spec 2` and
  int8 KV).
- **Per-start copy.** The profile with the preset's context goes to `logs/strata-run.json`
  (0600, no key), so the generated profile itself is never edited at run time.
- **Ready check.** It is engine-specific: for Strata, `/health` must return 200 with
  `"loaded": true`, within `STRATA_READY_TIMEOUT_S`.
- **Stopping and orphans.** As for llama-server: own session, SIGTERM, then SIGKILL after
  15 s, applied to the whole process group so the engine child (and `strata-vision`) never
  outlives the server.
  - The pidfile and orphan check also recognise a leftover `strata serve`, and its group.
  - `~/.local/bin/strata` is a launcher script that hands over to Python, so the orphan
    check can't rely on an exact command-line match.
  - *Builder's call:* record the process-group id and match on `strata serve --profile
    <our run file>`.

### Fallback to llama.cpp

`LocalServer` gets the engine choice through its command factory and ready check. The
fallback lives in one place: the start path.

1. The engine in use starts as `LOCAL_ENGINE`.
2. If a Strata start fails, the launcher falls back. Failures that count:
   - the process exits during the load;
   - `STRATA_READY_TIMEOUT_S` passes;
   - the profile or the binary is missing.

   *Builder's call:* failures that are not Strata's do **not** switch the engine. That
   covers the port being in use, a missing key file and router shutdown, because
   llama-server would hit them too.

   On a counted failure, the launcher:
   - logs the reason and the tail of Strata's log;
   - records `fallback_reason`;
   - switches the engine in use to `llama.cpp`;
   - waits until the Strata process group is gone, so both engines are never loaded at
     once;
   - starts llama-server **within the same start**, so the requests already waiting are
     served by llama.cpp instead of getting a 503.
3. *Builder's call (from review):* **Strata exiting on its own after it became ready also
   counts.** For example, it might run out of memory on a long document, or crash on its
   first picture after an update. Today `_watch` just marks the server stopped, so the next
   request would load Strata again and could crash again, paying a 30–40 s load each time.
   That breaks two anti-goals.
   - The watcher records the reason and switches the engine in use to llama.cpp. The next
     request starts llama-server.
   - Requests that were in flight when Strata crashed fail as they do today.
   - An exit during a stop the router asked for does not count.
   - *Known limit:* a Strata that stays up but answers every request with an error is not
     detected. Set `LOCAL_ENGINE=llama.cpp` by hand in that case.
4. It stays on llama.cpp until the router restarts. Idle stops and restarts use llama.cpp.
5. If llama-server then also fails, the waiting requests get a 503 that names both causes.

`LOCAL_ENGINE=llama.cpp` never touches Strata.

### `/router/status`

`local` gains:

```json
"engine": {"configured": "strata", "in_use": "llama.cpp",
           "fallback_reason": "strata: not ready after 180 s\n<log tail>"}
```

`local.problem` (from `local_problem()`) also reports a missing Strata binary or profile when
`LOCAL_ENGINE=strata`, the same way it reports missing llama.cpp files today.

### Logs

Strata's stdout and stderr go to `logs/local-server.log`, rotated per start, as llama-server's
do. Strata also writes its own engine log under `~/.local/state/strata/`; the router does
not manage it.

### Setup (`scripts/setup_mac.sh`)

Idempotent, no sudo, bash 3.2:

1. If `~/.local/bin/strata` is missing, download Strata's `install.sh` from its latest
   release, and run it. (It is user-space only, checks a SHA-256, and verifies a signed
   feed.)
2. Download `mmproj-BF16.gguf` into `models/qwen4-35b-a3b/UD-Q4_K_XL/`. Use the existing
   `models.py` path (Unsloth repo, Xet off), and check it against the pinned size and
   SHA-256. Strata's preparation does not fetch it.
3. Run the preparation step above for the router's model (`UD-Q4_K_XL`), with pictures on
   (`--vision gpu`). Skip it if the profile exists, its files are present, and the Strata
   version recorded in it matches the installed one.
4. Generate `config/strata.mac.json`. It records the Strata version, because its paths
   point into the versioned install folder (e.g. `terminal/0.1.77`).
5. Print the Strata version. Updates stay manual (`strata update`, then re-run setup and the
   bench). If the installed version differs from the profile's, `local_problem()` reports a
   stale profile, and the start counts as a Strata failure (fallback), not a crash loop.

The llama.cpp setup stays as it is, because it is the fallback.

### Testing (no GPU, no model, as today)

- A fake Strata server (`tests/fake_strata_server.py`): `/health` that returns
  `loaded: false` for a moment, then `true`, and a minimal `/v1/chat/completions`. It also
  has modes that crash at start or never become loaded.
- Profile generator: the key is stripped, the host is forced to `127.0.0.1`, the port is
  removed, the file mode is 0600, and a missing path is an error.
- Command building per preset: `--max-context` set; the key never in argv, and present in the
  env as `STRATA_API_KEY`.
- Ready check: a Strata server that answers 200 with `loaded: false` is not ready.
- Fallback:
  - a Strata crash at start, then llama.cpp serves the waiting requests;
  - a Strata ready timeout, likewise;
  - Strata exiting on its own after becoming ready: the next request uses llama.cpp;
  - an exit during a router-requested stop does not switch;
  - "port in use" does not switch;
  - the next start after an idle stop uses llama.cpp;
  - `LOCAL_ENGINE=llama.cpp` never starts Strata;
  - both engines failing gives a 503 naming both.
- Process group: stopping the fake Strata kills its child too.
- Status: the `engine` block in `/router/status`.
- The existing router tests keep passing with `LOCAL_ENGINE=llama.cpp`, and with the fake
  Strata server as the default engine where relevant.

## Done criteria

- All tests pass (`.venv/bin/pytest -q`).
- Live on the Mac with the 3090 unreachable: a request through the router starts Strata,
  `/router/status` shows `in_use: strata`, and these work through the router port:
  - `bench.run` code, tool and long100k;
  - a picture request.
- Live fallback: point `STRATA_BIN` at a broken path, restart the router, and a request is
  served by llama.cpp; status shows the reason.
- `ps` while Strata runs shows the key in no command line, and the key appears in no file the
  router wrote.
- README (Mac section) and CLAUDE.md updated: the engine setting, the fallback, the Strata
  setup, and the manual updates.

## Left to the builder

- The exact `strata launch` preparation flags, and how to find the run config it writes
  (`~/.local/state/strata/launch/<name>.json` today). It might be cleaner to use
  `strata serve --plan --output json` to validate the generated profile.
- Whether `--max-context` is set by editing the profile's `args` or by a `strata serve`
  option, if one exists.
- How `LocalServer` takes the engine (two command factories, or a small engine object with
  `cmd`, `env` and `is_ready`). Keep `LocalServer`'s public API and its current tests intact.
- Where the fallback flag lives, as long as it resets only on router restart.
- The `model` field: our clients send whatever `/v1/models` lists first. Check that Strata
  accepts the 3090's model name, or any name; if not, the router rewrites the field for the
  local engine.
