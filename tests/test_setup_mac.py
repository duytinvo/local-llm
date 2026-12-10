import re
import subprocess
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parent.parent / "scripts" / "setup_mac.sh"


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
