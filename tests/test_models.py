import models

LISTING = {
    "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf": 100,
    "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf": 50,
    "UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf": 120,
    "mmproj-F16.gguf": 10,
    "mmproj-F32.gguf": 20,
    "README.md": 1,
}


def test_match_files_selects_quant_and_mmproj():
    got = models.match_files(LISTING, ["UD-IQ4_XS/*", "mmproj-F16.gguf"])
    assert set(got) == {
        "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf",
        "mmproj-F16.gguf",
    }


def test_match_files_empty_when_no_match():
    assert models.match_files(LISTING, ["NOPE/*"]) == {}


def test_check_files_ok(tmp_path):
    (tmp_path / "a.gguf").write_bytes(b"x" * 5)
    assert models.check_files(tmp_path, {"a.gguf": 5}) == []


def test_check_files_reports_missing_and_wrong_size(tmp_path):
    (tmp_path / "a.gguf").write_bytes(b"x" * 3)
    problems = models.check_files(tmp_path, {"a.gguf": 5, "sub/b.gguf": 7})
    assert any("a.gguf" in p and "size" in p for p in problems)
    assert any("sub/b.gguf" in p and "missing" in p for p in problems)
