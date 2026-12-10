import re
import subprocess
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parent.parent / "scripts" / "setup_mac.sh"


def _bash_is_32() -> bool:
    out = subprocess.run(["/bin/bash", "--version"], capture_output=True, text=True).stdout
    return "version 3.2." in out


@pytest.mark.skipif(not _bash_is_32(), reason="/bin/bash is not bash 3.2 (macOS's)")
def test_setup_parses_in_bash32():
    assert subprocess.run(["/bin/bash", "-n", str(SETUP)]).returncode == 0


@pytest.mark.parametrize("pat", [r"\$\{\w+\^\^", r"\$\{\w+,,", r"declare -A", r"\bmapfile\b",
                                 r"\breadarray\b", r"\{\w+\}>", r"wait -n"])
def test_setup_avoids_bash4(pat):
    assert not re.search(pat, SETUP.read_text())


def test_setup_never_runs_sudo():
    for line in SETUP.read_text().splitlines():
        s = line.strip()
        assert not s.startswith("sudo "), line


def test_setup_key_and_models_are_safe():
    text = SETUP.read_text()
    assert 'mv -n "$f"' in text
    assert '[ ! -s "$KEY_DIR/key" ]' in text
    assert "key.tmp" in text


def test_setup_fetches_the_presets_model():
    text = SETUP.read_text()
    assert "router.presets download-spec" in text
    assert 'download.sh --quant "$QUANT" --mmproj "$MMPROJ"' in text
    assert "UD-IQ4_XS" not in text  # no quant hard-coded apart from the preset


def test_setup_prepares_strata():
    t = SETUP.read_text()
    assert "router.strata fetch-mmproj" in t and "router.strata generate" in t
    assert "router.strata scrub-keys" in t and "--no-api-key" in t and "--vision gpu" in t
    assert "--api-key " not in t  # never a key on a command line
    assert "releases/latest/download/install.sh" in t


def test_setup_skips_strata_prep_while_the_local_engine_runs():
    t = SETUP.read_text()
    guard = t.index("load_config().local_port")
    assert guard < t.index('"$STRATA" launch --model')  # checked before preparing
    assert 'curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$LOCAL_PORT/' in t
    assert "logs/local-server.pid" in t and 'kill -0 "$' in t
    assert ("stop the router's local engine first (e.g. stop the router service), "
            "then re-run scripts/setup_mac.sh") in t
