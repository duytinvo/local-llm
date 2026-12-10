from strata_pack_check import compare_types


def test_identical_types_have_no_problems():
    t = {"a": "Q4_K", "b": "F32"}
    assert compare_types(t, dict(t)) == []


def test_type_difference_names_tensor_and_both_types():
    problems = compare_types({"a": "Q4_K", "b": "F32"}, {"a": "Q8_0", "b": "F32"})
    assert len(problems) == 1
    assert "a" in problems[0] and "Q4_K" in problems[0] and "Q8_0" in problems[0]


def test_missing_tensor_in_pack_is_a_problem():
    problems = compare_types({"a": "Q4_K", "b": "F32"}, {"a": "Q4_K"})
    assert len(problems) == 1
    assert "b" in problems[0] and "missing" in problems[0]


def test_pack_only_tensor_is_ignored():
    assert compare_types({"a": "Q4_K"}, {"a": "Q4_K", "mtp.0.w": "F16"}) == []
