# Architecture

How the pieces of this repo fit together. The diagrams are Mermaid, so GitHub renders them
in place. For setup and usage see the [README](../README.md); for design decisions see
`docs/superpowers/specs/`.

## 1. System overview

One OpenAI-compatible endpoint, `http://127.0.0.1:8080/v1`, on each machine. Apps never
know which engine answered.

- **On the Mac,** `:8080` is the router. It forwards to the 3090 when that is up, and
  otherwise starts a local engine.
- **On the 3090,** `:8080` is the `llm` service itself. There is no router there: local apps
  talk to the engine directly, through the same port `tailscale serve` exposes to the tailnet,
  with the same key.
- **Other tailnet devices** use `https://<linux-host>.<tailnet>.ts.net/v1`.

```mermaid
flowchart LR
    subgraph MAC["MacBook M5 Max (64 GB)"]
        APP["Apps on the Mac<br/>(OpenAI SDK, curl, editors)"]
        ROUTER["Router<br/>python -m router<br/>127.0.0.1:8080<br/>(launchd agent)"]
        STRATA_MAC["Strata (Metal)<br/>127.0.0.1:8081<br/>started on demand"]
        LLAMA_MAC["llama-server (Metal)<br/>127.0.0.1:8081<br/>fallback"]
        APP -->|"/v1/*, Bearer key"| ROUTER
        ROUTER -->|"3090 down"| STRATA_MAC
        ROUTER -.->|"Strata failed (sticky)"| LLAMA_MAC
    end

    subgraph NET["Tailnet"]
        TS["tailscale serve<br/>https://#lt;linux-host#gt;.#lt;tailnet#gt;.ts.net"]
    end

    subgraph LINUX["Linux RTX 3090 (24 GB VRAM, 62 GB RAM)"]
        APP_LINUX["Apps on the 3090<br/>(OpenAI SDK, curl, editors)"]
        SVC["llm systemd user service<br/>serve_llm.sh<br/>127.0.0.1:8080"]
        APP_LINUX -->|"/v1/*, Bearer key<br/>(no router)"| SVC
        STRATA_3090["Strata (CUDA, sm_86)<br/>default: ENGINE=strata, max 192K"]
        LLAMA_3090["llama-server (CUDA)<br/>presets fast / long / max"]
        SVC -->|"ENGINE=strata"| STRATA_3090
        SVC -.->|"ENGINE=llama.cpp"| LLAMA_3090
    end

    OTHER["Other tailnet devices"]
    ROUTER ==>|"3090 up (REMOTE_URL)"| TS
    OTHER --> TS
    TS --> SVC
```

- **Everything binds `127.0.0.1`.** The only remote access is `tailscale serve` (HTTPS, tailnet
  only).
- **The API key** lives in `~/.config/local-llm/key` (mode 0600) on both machines, and they
  must match. It reaches Strata only through `STRATA_API_KEY`, never argv.
- **The model** is Qwen4-35B-A3B: MoE with ~3B active parameters, vision, and MTP speculative
  decoding. The ~11.5 GB engram table (`per_layer_token_embd`) stays in RAM.

## 2. Mac router (`router/`)

```mermaid
flowchart TB
    REQ["/v1 request"] --> PROXY

    subgraph APPPY["app.py"]
        PROXY["proxy()<br/>1. key check (hmac)<br/>2. pick_backend(health.fresh_state())"]
        FWD["_forward() / _relay()<br/>streams the response<br/>adds X-Router-Backend"]
        STATUS["/router/status, /health"]
    end

    subgraph HEALTHPY["health.py: RemoteHealth"]
        PROBE["probe REMOTE_URL/health<br/>every HEALTH_INTERVAL_S<br/>(Strata 'loaded': false counts as down)"]
        STATE{"state"}
        PROBE --> STATE
    end

    subgraph LOCALPY["local_server.py: LocalServer"]
        ENSURE["ensure_ready()<br/>single-flight start"]
        LEASE["lease()<br/>counts in-flight requests"]
        STOP["request_stop()<br/>drain leases, then stop<br/>cancel_stop() on flapping"]
        IDLE["idle_watch()<br/>stop after IDLE_TIMEOUT_S"]
        REAP["reap_orphan()<br/>engine left by a crashed router"]
        FALLBACK["_switch_to_fallback()<br/>sticky until router restart"]
    end

    subgraph ENGINESPY["engines.py: make_engines()"]
        E1["Engine 'strata'<br/>strata.py: run profile, STRATA_API_KEY env,<br/>ready = /health loaded:true"]
        E2["Engine 'llama.cpp'<br/>presets.py: build_args()<br/>ready = /health 200"]
    end

    PROXY -->|"state up"| FWD
    PROXY -->|"state down"| ENSURE --> LEASE --> FWD
    STATE -->|"down after HEALTH_FAILS_DOWN<br/>(aborts in-flight remote requests)"| PROXY
    STATE -->|"up after HEALTH_UP_CONFIRM"| STOP
    ENSURE --> E1
    E1 -.->|"failed to start / exited"| FALLBACK --> E2
    CFG["config.py<br/>router.env, then router.local.env,<br/>then the environment"] --> PROXY
```

- **The engine group:** an engine runs as its own process group, and the router stops the whole
  group.
- **Stopping the engine now:** `launchctl kickstart -k gui/$(id -u)/com.local-llm.router`
  restarts the router, whose shutdown stops the engine.
- **Watching Strata:** `strata monitor --url http://127.0.0.1:8081`.

## 3. 3090 `llm` service (`scripts/`, `systemd/`)

```mermaid
flowchart TB
    UNIT["systemd/llm.service<br/>Restart=always<br/>RestartPreventExitStatus=2 (config error)"] --> SERVE_LLM

    SERVE_LLM["serve_llm.sh<br/>reads config/llm.env<br/>overridden by config/llm.local.env"]
    SWITCH["llm_engine.sh #lt;strata|llama.cpp#gt; [preset]<br/>writes llm.local.env, restarts, waits until ready<br/>rollback: llm_engine.sh llama.cpp fast"] -.-> SERVE_LLM

    SERVE_LLM -->|"ENGINE=strata"| SERVE_STRATA["serve_strata.sh --service<br/>config/strata.presets.env<br/>UD-IQ4_XS, spec 3 / min-p 0.35, 192K"]
    SERVE_LLM -->|"ENGINE=llama.cpp"| SERVE["serve.sh #lt;preset#gt;<br/>config/presets.env<br/>-ot per_layer_token_embd=CPU<br/>--load-mode none --lazy-mode off"]

    SERVE_STRATA --> P8080["127.0.0.1:8080"]
    SERVE --> P8080
    P8080 --> EXPOSE["expose.sh: tailscale serve :443 → :8080"]
```

- **Manual and evaluation runs** of Strata (`serve_strata.sh` without `--service`,
  `strata_eval.sh`) use `:8081`, so they never collide with the service.
- **After any llama.cpp update**, run `scripts/check_flags.sh` before anything else.

## 4. Setup, tuning and benchmarks

```mermaid
flowchart LR
    subgraph SETUP["Setup"]
        S_LINUX["setup.sh + download.sh<br/>(Linux: CUDA, llama.cpp sm_86, models)"]
        S_STRATA["setup_strata.sh<br/>(Linux: pinned Strata build, packs,<br/>strata_pack_check.py)"]
        S_MAC["setup_mac.sh<br/>(Mac: llama.cpp Metal, Strata,<br/>router.strata generate → strata.mac.json)"]
    end

    subgraph TUNE["Tuners (write configs, never hand-edited)"]
        T_LINUX["tune.py → config/presets.env"]
        T_MAC["tune_mac.py → config/presets.mac.env"]
        T_STRATA["strata_eval.py → config/strata.presets.env"]
    end

    subgraph BENCH["bench/"]
        HARNESS["harness.py + workloads.py<br/>code, prose, tool, long32k, long100k<br/>truncation check, --model"]
        QUALITY["quality.py<br/>scored prompts, code sandbox"]
        RUN["python -m bench.run<br/>any OpenAI-compatible endpoint"]
        RESULTS[("bench/results/results.jsonl")]
        REPORT["report.py → docs/benchmarks.md"]
        RUN --> HARNESS --> RESULTS --> REPORT
    end

    S_LINUX --> T_LINUX
    S_MAC --> T_MAC
    S_STRATA --> T_STRATA
    T_LINUX --> HARNESS
    T_MAC --> HARNESS
    T_STRATA --> HARNESS
    T_STRATA --> QUALITY
    DETECT["detect_thinking.py<br/>→ config/client.#lt;host#gt;.env<br/>(thinking-off field)"] --> RUN
```

- **Benchmark numbers come only from measurements.** `docs/benchmarks.md` and the
  `config/presets*.env` files are generated.
- **Tests** (`tests/`) use stub servers (`fake_llama_server.py`, `fake_strata_server.py`,
  `fake_openai_server.py`), so nothing needs a GPU or the model.

## Where things live

| Path | What |
|---|---|
| `router/` | Mac router: `app.py`, `health.py`, `local_server.py`, `engines.py`, `strata.py`, `presets.py`, `config.py` |
| `scripts/` | Setup, serving, tuning and service scripts for both machines |
| `bench/` | Benchmark harness, quality scorer, results, report |
| `config/` | Presets (tuner output), router settings, engine choice, per-host client fields |
| `systemd/` | The 3090's `llm` user service |
| `docs/superpowers/` | Specs and plans: the source of truth for design decisions |
| `tests/` | pytest suite with stub servers |
