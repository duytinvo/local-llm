import plistlib

import gpu_limit


def test_instructions_none_at_target():
    assert gpu_limit.instructions(57344, 57344) is None
    assert gpu_limit.instructions(60000, 57344) is None


def test_instructions_when_default():
    t = gpu_limit.instructions(0, 57344)
    assert "sudo sysctl iogpu.wired_limit_mb=57344" in t and "LaunchDaemons" in t
    plist = f"/Library/LaunchDaemons/{gpu_limit.DAEMON_LABEL}.plist"
    assert f".venv/bin/python scripts/gpu_limit.py plist | sudo tee {plist}" in t
    assert f"sudo chown root:wheel {plist}" in t
    assert f"sudo launchctl bootstrap system {plist}" in t
    assert t.index("sysctl") < t.index("tee") < t.index("chown") < t.index("bootstrap")


def test_daemon_plist():
    d = plistlib.loads(gpu_limit.daemon_plist(57344))
    assert d["Label"] == gpu_limit.DAEMON_LABEL
    assert d["ProgramArguments"] == ["/usr/sbin/sysctl", "iogpu.wired_limit_mb=57344"]
    assert d["RunAtLoad"] is True


def test_target_env():
    assert gpu_limit.target_mb({"GPU_WIRED_LIMIT_MB": "50000"}) == 50000
    assert gpu_limit.target_mb({}) == 57344
