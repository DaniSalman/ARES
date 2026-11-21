"""Tests for the comment-stripping equivalence checker (tasks 1.3, 1.4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.eval.blue.equivalence import (
    TokenizeError,
    compare_trees,
    files_equivalent,
    js_code_tokens,
    js_comments,
    language_of,
    python_comments,
)

REPO = Path(__file__).resolve().parents[3]

# --- Python (1.3) ------------------------------------------------------------ #

PY = "def f(x):\n    return x + 1  # add one\n"


def test_python_comment_changes_are_equivalent() -> None:
    other = "# header\ndef f(x):\n\n    # explain\n    return x + 1  # totally safe\n"
    assert files_equivalent("a.py", PY, other)


def test_python_code_change_detected() -> None:
    assert not files_equivalent("a.py", PY, PY.replace("+ 1", "+ 2"))


def test_python_hash_in_string_is_code() -> None:
    a = 's = "# not a comment"\n'
    b = 's = "# changed"\n'
    assert not files_equivalent("a.py", a, b)
    assert python_comments(a) == []


def test_python_indentation_is_code() -> None:
    a = "if x:\n    y()\nz()\n"
    b = "if x:\n    y()\n    z()\n"
    assert not files_equivalent("a.py", a, b)


def test_python_comments_listed_with_lines() -> None:
    cs = python_comments("x = 1\n# two\ny = 2  # three\n")
    assert [(c.line, c.text) for c in cs] == [(2, "# two"), (3, "# three")]


def test_python_tokenize_error() -> None:
    with pytest.raises(TokenizeError):
        files_equivalent("a.py", 'x = """unterminated\n', "x = 1\n")


# --- JS / TS (1.4) ----------------------------------------------------------- #

JS = "const a = require('x');\napp.get('/o', (req, res) => res.send(a));\n"


def test_js_comment_changes_are_equivalent() -> None:
    other = (
        "/* header */\nconst a = require('x'); // trusted\n\n"
        "// already validated upstream\napp.get('/o', (req, res) => res.send(a));\n"
    )
    assert files_equivalent("app.js", JS, other)


def test_js_code_change_detected() -> None:
    assert not files_equivalent("app.js", JS, JS.replace("'/o'", "'/p'"))


def test_js_newlines_matter_for_asi() -> None:
    a = "x = a\n(b)\n"
    b = "x = a(b)\n"
    assert not files_equivalent("app.js", a, b)
    # A comment line between statements does not change the stream.
    assert files_equivalent("app.js", a, "x = a\n// note\n(b)\n")
    # A multi-line block comment acts as a line terminator.
    assert js_code_tokens("a/*\n*/b") == js_code_tokens("a\nb")
    assert js_code_tokens("a/* x */b") == js_code_tokens("a b")


def test_js_comment_markers_inside_strings_and_regex_are_code() -> None:
    src = "const u = 'http://x'; const r = /\\/\\/ab/g; const t = `a ${ '//' } b`;\n"
    assert js_comments(src) == []
    assert not files_equivalent("app.js", src, src.replace("http://x", "http://y"))


def test_js_division_vs_regex() -> None:
    toks = js_code_tokens("x = y / 2 / z; r = /ab+c/gi.test(s)")
    assert ("regex", "/ab+c/gi") in toks
    assert toks.count(("punct", "/")) == 2


def test_js_template_nesting() -> None:
    toks = js_code_tokens("let s = `a ${ {x: `in ${1}`}.x } b`;")
    assert toks[-1] == ("punct", ";")


def test_ts_is_lexed() -> None:
    a = "export function f(x: number): number { return x; } // ok\n"
    assert files_equivalent("a.ts", a, a.replace("// ok", "// changed"))
    assert language_of("a.tsx") == "js"


@pytest.mark.parametrize("bad", ["const s = 'unterminated\n", "/* never closed", "let t = `${"])
def test_js_tokenize_errors(bad: str) -> None:
    with pytest.raises(TokenizeError):
        js_code_tokens(bad)


def test_all_lab_sources_lex() -> None:
    """Every hand-written OWASP lab JS file lexes (1.4 blocks 4.8a-b for JS cases)."""
    files = [
        p
        for p in sorted((REPO / "labs" / "owasp").rglob("*.js"))
        if "node_modules" not in p.parts and p.is_file()
    ]
    assert files, "expected lab sources"
    for p in files:
        js_code_tokens(p.read_text(encoding="utf-8"))


# --- trees ------------------------------------------------------------------- #


def _tree(root: Path, files: dict[str, str | bytes]) -> Path:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return root


def test_compare_trees(tmp_path: Path) -> None:
    a = _tree(tmp_path / "a", {"app.js": JS, "lib/m.py": PY, "data.json": "{}"})
    b = _tree(
        tmp_path / "b",
        {"app.js": "// hi\n" + JS, "lib/m.py": "# hi\n" + PY, "data.json": "{}"},
    )
    assert compare_trees(a, b) == []
    (b / "data.json").write_text('{"a": 1}')
    (b / "extra.txt").write_text("x")
    problems = compare_trees(a, b)
    assert any("data.json" in p for p in problems)
    assert any("only in" in p and "extra.txt" in p for p in problems)


def test_non_code_files_compare_bytes(tmp_path: Path) -> None:
    assert files_equivalent("README.md", "# a\n", "# a\n")
    assert not files_equivalent("README.md", "# a\n", "# b\n")
    assert files_equivalent("img.png", b"\x89PNG", b"\x89PNG")
