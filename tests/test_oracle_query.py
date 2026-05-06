from codesherpa.utils.oracle_query import build_contains_boolean_query, escape_like_pattern


def test_escape_like_percent_underscore():
    assert escape_like_pattern("a%b_c\\") == "a\\%b\\_c\\\\"


def test_contains_boolean_from_identifier():
    q = build_contains_boolean_query("def foo_bar")
    assert q is not None
    assert "def" in q
    assert "foo_bar" in q
    assert " AND " in q


def test_contains_none_for_empty():
    assert build_contains_boolean_query("") is None
    assert build_contains_boolean_query("   ") is None


def test_contains_none_for_no_tokens():
    assert build_contains_boolean_query("@@@###") is None
