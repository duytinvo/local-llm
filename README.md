# local-llm

A private, OpenAI-compatible LLM endpoint for a local assistant: **Qwen4-35B-A3B**
(MoE, ~3B active, vision) served by llama.cpp and tuned for decode speed.

- **Linux / RTX 3090 (24 GB)**: the main server. UD-IQ4_XS, everything on the GPU except
  the ~11.5 GB engram table, which stays in RAM, plus MTP speculative decoding. Exposed to
  your tailnet over HTTPS.
- **MacBook (M5 Max, 64 GB)**: a router on `127.0.0.1:8080` that forwards to the 3090 when
  it is reachable. When it isn't, the router starts a local llama-server (Metal) on demand
  and stops it again once the 3090 is back, or after it has been idle.

Apps on either machine use the same endpoint and never need to know which backend answered:

```
http://127.0.0.1:8080/v1        API key: ~/.config/local-llm/key
```

```
 Mac app ──► router :8080 ──(3090 up)──► https://<linux-host>.<tailnet>.ts.net ──► llama-server :8080 (3090)
                         └─(3090 down)─► llama-server :8081 (Metal, started on demand)
```

## Status

| Sub-project | What | State |
|---|---|---|
| 1a | 3090 baseline: build, presets, benchmark harness, tuner, systemd, Tailscale | code done; live tuning, service and `tailscale serve` pending |
| 1b | Mac server + router | merged (#1, #3); tuned on the M5 Max |
| 1c | [Strata](https://github.com/Niko1221/Strata) engine on the 3090 | later, if the benchmarks justify it |

Designs and plans: `docs/superpowers/specs/`, `docs/superpowers/plans/`.
Research notes: `docs/research/`. Benchmarks: `docs/benchmarks.md`.

## Use it

```python
from openai import OpenAI
from pathlib import Path

client = OpenAI(base_url="http://127.0.0.1:8080/v1",
                api_key=Path("~/.config/local-llm/key").expanduser().read_text().strip())
model = client.models.list().data[0].id          # the GGUF name; differs per machine
r = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "Hello"}],
    # extra_body=<THINKING_OFF_JSON>,            # see "Thinking off" below
)
print(r.choices[0].message.content)
```

Streaming, tool calls and images (`image_url` content parts) all work the same way.

**Thinking off:** `scripts/detect_thinking.py` finds the request field that turns Qwen's
thinking off and writes it as `THINKING_OFF_JSON=...` to `config/client.$(hostname -s).env`
(falling back to `config/client.env`). Merge that JSON into the request body (in the
OpenAI SDK, `extra_body=`).

## Linux / 3090 setup

Ubuntu 24.04, NVIDIA driver installed. `setup.sh` is idempotent and uses sudo for apt.

```bash
scripts/setup.sh              # CUDA toolkit 13, Tailscale, venv, llama.cpp (sm_86), API key
scripts/check_flags.sh        # every required llama-server flag must print "ok"
scripts/download.sh           # ~33 GB to models/ (--verify-only to just check sizes)
sudo tailscale up --operator=$USER   # then enable MagicDNS + HTTPS certs in the admin console

scripts/serve.sh fast &       # first run; then:
.venv/bin/python scripts/detect_thinking.py
.venv/bin/python scripts/smoke_test.py         # basic, stream, tools, vision
kill %1

.venv/bin/python scripts/tune.py               # ~1–2 h; rewrites config/presets.env + docs/benchmarks.md
```

Then install the systemd user service and expose it with `tailscale serve` (1a Tasks 12–13,
pending; see the plan).

**Presets** (`config/presets.env`, values written by the tuner):

| preset | context | for |
|---|---|---|
| `fast` | 32K | everyday chat and code (service default) |
| `long` | 128K | documents, codebases |
| `max` | 192K | very large inputs |

`scripts/serve.sh <preset> [--dry-run]` binds `127.0.0.1` only, always requires the key,
and prints an OOM hint if the preset doesn't fit.

## Mac setup

Apple silicon. `setup_mac.sh` is idempotent, bash 3.2-safe and never runs sudo: it prints
any sudo commands (GPU wired-memory limit) as TODOs at the end.

```bash
scripts/setup_mac.sh          # venv, llama.cpp (Metal), key, preset's model files, GPU limit, Tailscale check
echo 'REMOTE_URL=https://<linux-host>.<tailnet>.ts.net' > config/router.local.env
.venv/bin/python scripts/router_service.py install   # launchd agent: starts the router at login
.venv/bin/python scripts/router_service.py status
```

- **The API key must match.** Copy `~/.config/local-llm/key` from the Linux box to the Mac.
- **Router settings:** `config/router.env`. Machine-specific overrides go in
  `config/router.local.env` (git-ignored).
- **Local presets:** `config/presets.mac.env`. The router uses `LOCAL_PRESET` (default
  `max`). Re-tune with `.venv/bin/python scripts/tune_mac.py` (`--quick` for a short run).
- **Status:** `curl -s 127.0.0.1:8080/router/status` shows remote health, local server
  state, and where requests are going. Every response carries an `X-Router-Backend:
  remote|local` header.

## Benchmark any endpoint

```bash
.venv/bin/python -m bench.run --engine llama.cpp \
  --engine-version $(git -C llama.cpp rev-parse --short HEAD) \
  --preset fast --workloads code prose tool long32k long100k
```

Results are appended to `bench/results/results.jsonl` and summarised in `docs/benchmarks.md`.

## Operate

- **Tests:** `.venv/bin/pytest` (Linux-only `serve.sh` tests are skipped on macOS).
- **Logs:** `logs/` (server, router, local server). On Linux the service logs to
  `journalctl --user -u llm -f`.
- **Updating llama.cpp:** re-run the setup script, then `scripts/check_flags.sh`, then re-tune.
  Upstream renames flags. For example `--no-mmap` became `--load-mode none`, and the new
  `--lazy-mode` must be `off` to keep the engram table resident.
- **Slow model downloads:** `download.sh` disables HF Xet by default because it stalled on
  this network.
