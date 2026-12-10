"""Fixed benchmark workloads. Identical across engines and machines."""
from __future__ import annotations

import functools
import random
from dataclasses import dataclass, field
from typing import Callable

_PLACES = ["Ardmore", "Bexley", "Calder", "Dunmore", "Elstow", "Fenwick", "Glenrock",
           "Harlow", "Ivybridge", "Jedburgh", "Kelso", "Lydney"]
_VERBS = ["built", "repaired", "lost", "sold", "discovered", "imported", "planted", "exported"]
_THINGS = ["bridges", "windmills", "ships", "libraries", "orchards", "lighthouses",
           "schools", "printing presses", "canals", "clock towers"]


# Calibrated on Qwen4: this digit-heavy text yields ~2.5 chars/token (the 128K-char
# document measured 50,914 prompt tokens), not the ~4 of ordinary prose.
CHARS_PER_TOKEN = 2.5


@functools.lru_cache(maxsize=8)
def make_document(approx_tokens: int, seed: int = 0) -> str:
    """Deterministic pseudo-historical document of ~approx_tokens tokens (~2.5 chars/token)."""
    rng = random.Random(seed)
    parts: list[str] = []
    tokens = 0
    while tokens < approx_tokens:
        s = (f"In {rng.randint(1700, 2020)}, the town of {rng.choice(_PLACES)} "
             f"{rng.choice(_VERBS)} {rng.randint(2, 900)} {rng.choice(_THINGS)}. ")
        parts.append(s)
        tokens += len(s) / CHARS_PER_TOKEN
    return "".join(parts)


def _nonempty(text: str, name: str | None, args: str) -> bool:
    return bool(text.strip())


def _weather_call(text: str, name: str | None, args: str) -> bool:
    return name == "get_weather" and "paris" in args.lower()


@dataclass(frozen=True)
class Workload:
    name: str
    prompt: Callable[[], str]
    max_tokens: int = 512
    tools: list | None = None
    check: Callable[[str, str | None, str], bool] = field(default=_nonempty)
    # Fewest prompt tokens the server must report, so a truncated document fails the run.
    min_prompt_tokens: int | None = None

    def messages(self, nonce: str) -> list[dict]:
        # Unique prefix per run defeats server-side prompt caching, so prefill is measured.
        return [{"role": "user", "content": f"[run {nonce}]\n{self.prompt()}"}]


WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}

_SUMMARIZE = ("\n\nSummarize the document above in detail: list at least 30 distinct "
              "events with their years and towns.")

WORKLOADS: dict[str, Workload] = {
    "code": Workload(
        "code",
        lambda: ("Write a complete, production-quality Python module implementing a "
                 "thread-safe LRU cache with per-entry TTL, type hints, docstrings, and a "
                 "full pytest test suite. Output only code."),
    ),
    "prose": Workload(
        "prose",
        lambda: ("Write a detailed essay of at least 1500 words on the history of "
                 "lighthouses, from antiquity to automation."),
    ),
    "tool": Workload(
        "tool",
        lambda: "What's the weather in Paris right now?",
        tools=[WEATHER_TOOL],
        check=_weather_call,
    ),
    # Measured: ~30,900 and ~96,450 prompt tokens on Qwen4.
    "long32k": Workload("long32k", lambda: make_document(32_000) + _SUMMARIZE,
                        min_prompt_tokens=28_000),
    "long100k": Workload("long100k", lambda: make_document(100_000) + _SUMMARIZE,
                         min_prompt_tokens=90_000),
}
