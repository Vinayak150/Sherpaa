from codesherpa.parsing.dependencies import extract_dependencies


def test_python_imports():
    src = "from os import path\nimport json\n"
    d = extract_dependencies("python", src)
    assert "json" in d or "os" in d


def test_js_imports():
    src = 'import x from "./foo"\nconst a = require("bar")\n'
    d = extract_dependencies("javascript", src)
    assert any("foo" in x or "bar" in x for x in d)
