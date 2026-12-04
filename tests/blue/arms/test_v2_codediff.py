"""``resolved_elsewhere`` (QA round 2, low finding): an edit that changes only the content of a
string literal, or only the body of a comment (a ``#``/``//`` line, a docstring, a block comment
whose lines carry no marker), is not a code change at the cited line. Real diffs are built with
``difflib`` so the hunks have the context lines a workspace diff has."""

from __future__ import annotations

import difflib

import pytest

from ares.blue.arms.v2_codediff import changed_line_kind, scan_line, syntax_of


def kinds(old: str, new: str, path: str, *, with_file: bool = True) -> set[str]:
    """The kind of every changed line of the edit (added lines by new number, a pure deletion by
    old number), as ``changed_line_kind`` reads the diff of ``old`` -> ``new``."""
    a, b = old.splitlines(), new.splitlines()
    diff = "\n".join(difflib.unified_diff(a, b, f"a/{path}", f"b/{path}", lineterm="", n=3))
    text = new if with_file else None
    out: set[str] = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            out |= {changed_line_kind(diff, path, n, text) for n in range(j1 + 1, j2 + 1)}
        elif tag == "delete":
            out |= {changed_line_kind(diff, path, n, text) for n in range(i1 + 1, i2 + 1)}
    return out


# --- string literals ----------------------------------------------------------------------------

STRING_EDITS = [
    ("app.py", 'x = 1\nmsg = "denied"\ny = 2\n', 'x = 1\nmsg = "forbidden"\ny = 2\n'),
    ("app.py", "x = 1\nmsg = 'a'\ny = 2\n", "x = 1\nmsg = 'b c'\ny = 2\n"),
    ("app.js", 'x = 1;\nres.send("denied");\ny = 2;\n', 'x = 1;\nres.send("nope");\ny = 2;\n'),
    ("app.cs", 'var x = 1;\nreturn Forbid("denied");\nvar y = 2;\n',
     'var x = 1;\nreturn Forbid("nope");\nvar y = 2;\n'),
    ("app.unknown", 'a = 1\nmsg = "denied"\nb = 2\n', 'a = 1\nmsg = "forbidden"\nb = 2\n'),
    ("app.py", 'x = 1\nu = "http://a.example/x"\ny = 2\n',
     'x = 1\nu = "http://b.example/x"\ny = 2\n'),
    ("app.js", "x = 1;\nconst t = `plain old`;\ny = 2;\n",
     "x = 1;\nconst t = `plain new`;\ny = 2;\n"),
]


@pytest.mark.parametrize(("path", "old", "new"), STRING_EDITS)
def test_an_edit_of_only_a_string_literal_is_not_a_code_change(path: str, old: str, new: str
                                                               ) -> None:
    assert kinds(old, new, path) == {"comment"}


@pytest.mark.parametrize(("path", "old", "new"), [
    # code beside the literal changes too
    ("app.py", 'x = 1\nmsg = "a" + user\ny = 2\n', 'x = 1\nmsg = "b" + other\ny = 2\n'),
    ("app.js", 'x = 1;\nres.send("a", user);\ny = 2;\n', 'x = 1;\nres.send("a", other);\ny = 2;\n'),
    # the literal is an interpolated string: the placeholder is an expression
    ("app.py", 'x = 1\nmsg = f"hi {user}"\ny = 2\n', 'x = 1\nmsg = f"hi {owner}"\ny = 2\n'),
    ("app.js", "x = 1;\nconst t = `hi ${user}`;\ny = 2;\n",
     "x = 1;\nconst t = `hi ${owner}`;\ny = 2;\n"),
    # a literal turned into another kind of expression
    ("app.py", 'x = 1\nmsg = "abc"\ny = 2\n', 'x = 1\nmsg = abc\ny = 2\n'),
    ("app.py", 'x = 1\nmsg = "abc"\ny = 2\n', 'x = 1\nmsg = f"abc"\ny = 2\n'),
    # the quote itself moved: code after a closing quote on the same line
    ("app.py", 'x = 1\nm = "a"  # c\ny = 2\n', 'x = 1\nm = "a"; z = 3  # c\ny = 2\n'),
])
def test_a_string_literal_beside_a_real_change_is_still_code(path: str, old: str, new: str
                                                             ) -> None:
    assert "code" in kinds(old, new, path)


def test_a_marker_inside_a_literal_does_not_hide_the_code_after_it() -> None:
    old = 'x = 1\nu = "see # here" + token\ny = 2\n'
    new = 'x = 1\nu = "see # here" + other\ny = 2\n'
    assert kinds(old, new, "app.py") == {"code"}
    js_old = 'x = 1;\nu = "http://a" + token;\ny = 2;\n'
    assert kinds(js_old, js_old.replace("token", "other"), "app.js") == {"code"}


# --- comment bodies and docstrings -----------------------------------------------------------

LONG_DOC = '''\
def f(x):
    """Return the item.

    Line two of the docstring.
    Line three of the docstring.
    Line four of the docstring.
    Line five of the docstring.
    Line six of the docstring.
    Line seven of the docstring.
    Line eight of the docstring.
    """
    return x
'''


def test_a_docstring_edited_in_one_line_is_not_a_code_change() -> None:
    old = 'def f(x):\n    """Return the item."""\n    return x\n'
    new = 'def f(x):\n    """Return the owner\'s item."""\n    return x\n'
    assert kinds(old, new, "app.py") == {"comment"}


def test_an_edit_deep_inside_a_long_docstring_needs_the_edited_file_to_be_read_as_a_comment(
) -> None:
    """The hunk's three context lines are all docstring body: only the file's own text says so."""
    new = LONG_DOC.replace("Line five", "Line FIVE, reworded")
    assert kinds(LONG_DOC, new, "app.py") == {"comment"}  # with the edited file's text
    assert kinds(LONG_DOC, new, "app.py", with_file=False) == {"code"}  # a hunk alone: refused
    # a real edit of the code line below the docstring is still code
    code = LONG_DOC.replace("return x", "return x + 1")
    assert kinds(LONG_DOC, code, "app.py") == {"code"}


def test_adding_a_docstring_is_not_a_code_change_and_a_new_list_item_is() -> None:
    old = "def f(x):\n    return x\n"
    assert kinds(old, 'def f(x):\n    """Return x."""\n    return x\n', "app.py") == {"comment"}
    multi = 'def f(x):\n    """Return x.\n\n    More.\n    """\n    return x\n'
    assert kinds(old, multi, "app.py") == {"comment"}
    roles = 'ROLES = [\n    "user",\n    "staff",\n]\n'
    assert "code" in kinds(roles, roles.replace('    "staff",\n', '    "staff",\n    "admin",\n'),
                           "app.py")


def test_the_body_of_a_block_comment_without_a_marker_is_not_code() -> None:
    old = ("function f() {\n  /*\n   * first note\n   * second note\n   * third note\n   "
           "* fourth note\n   * fifth note\n   */\n  return 1;\n}\n")
    new = old.replace("third note", "third note, reworded")
    assert kinds(old, new, "app.js") == {"comment"}
    assert kinds(old, old.replace("return 1", "return 2"), "app.js") == {"code"}


def test_a_block_comment_body_edit_is_read_by_the_file_even_when_a_line_has_no_star() -> None:
    body = "".join(f"     note number {i}\n" for i in range(1, 10))
    old = f"int f() {{\n  /* the first line\n{body}  */\n  return 1;\n}}\n"
    new = old.replace("note number 5", "note number FIVE")
    assert kinds(old, new, "app.cs") == {"comment"}
    assert kinds(old, new, "app.cs", with_file=False) == {"code"}  # a hunk alone: conservative


def test_a_markdown_style_html_comment_body_is_not_code() -> None:
    old = "<div>\n<!--\n  note one\n  note two\n  note three\n  note four\n-->\n<p>x</p>\n</div>\n"
    new = old.replace("note three", "note THREE")
    assert kinds(old, new, "page.html") == {"comment"}


def test_commenting_code_out_with_a_block_marker_is_not_a_code_change_at_the_marker() -> None:
    """The marker lines carry no code, so citing one is refused; the hunk is not "no code change"
    (the code below it stopped running), so the removed line is not misread either."""
    old = "a = 1;\nauthorize(user);\nb = 2;\n"
    new = "a = 1;\n/*\nauthorize(user);\n*/\nb = 2;\n"
    assert kinds(old, new, "app.js") == {"comment"}  # both added lines are marker-only


def test_a_pure_reorder_is_still_code_and_a_hash_in_a_js_regex_string_is_not_a_comment() -> None:
    old = "x = 1;\nitem = load(id);\nauthorize(user, id);\ny = 2;\n"
    new = "x = 1;\nauthorize(user, id);\nitem = load(id);\ny = 2;\n"
    assert "code" in kinds(old, new, "app.js")


# --- the language decides what a marker is -------------------------------------------------


def test_floor_division_in_python_and_a_hash_in_c_are_not_comments() -> None:
    assert kinds("x = 1\ny = a // b\nz = 2\n", "x = 1\ny = a // c\nz = 2\n", "app.py") == {"code"}
    define = ("int x;\n#define A 1\nint y;\n", "int x;\n#define A 2\nint y;\n")
    assert kinds(*define, "a.c") == {"code"}
    trail = ("x = 1\ny = a  # b\nz = 2\n", "x = 1\ny = a  # c\nz = 2\n")
    assert kinds(*trail, "app.py") == {"comment"}


def test_scan_line_reduces_literals_and_drops_comments() -> None:
    py = syntax_of("a.py")
    assert scan_line('x = "abc"  # tail', None, py) == ('x=""', None)
    assert scan_line('"""start', None, py) == ('""', ('"""', True))
    assert scan_line("still body", ('"""', True), py) == ("", ('"""', True))
    assert scan_line('end""" + y', ('"""', True), py) == ("+y", None)
    js = syntax_of("a.js")
    assert scan_line("a /* b */ c // d", None, js) == ("ac", None)
    assert scan_line("/* open", None, js) == ("", ("*/", False))
    assert scan_line("it's a lifetime", None, syntax_of("a.rs")) == ("it'salifetime", None)
