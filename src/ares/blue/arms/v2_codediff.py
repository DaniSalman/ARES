"""What a cited line of a unified diff is: a real code change, or not (v2 ``resolved_elsewhere``).

``resolved_elsewhere`` may cite a line the model CHANGED as the reason a hit is already resolved.
The cited line must be a real code change: not a blank or comment line, not a whitespace-only,
comment-only or string-literal-only edit, not an unchanged context line of a hunk. Every
mis-reading here errs toward "not code" (the claim is refused and the model must patch or triage
the hit itself), never toward accepting a comment as a fix.

The text of a hunk is read by a small scanner that drops comments and the CONTENT of string
literals (an edit of only such text is not a code change), tracking multi-line constructs
(a docstring, a ``/* */`` or ``<!-- -->`` comment, a template literal) across the lines of a hunk.
With the edited file's text (``new_text``) the state at the start of every hunk is exact, so an
edit inside a docstring or a block comment whose lines carry no marker is read correctly; without
it each hunk starts in code. A literal that holds ``{`` or ``}`` (an interpolated string) is kept
as code: its placeholders are expressions.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# a line that is only the middle or end of a block comment, or an SQL/Lua comment, whatever the
# language (the scanner has no state to tell for a hunk that starts mid-comment)
_COMMENT_LEFTOVER = re.compile(r"^(?:\*(?:\s|/|$)|\*/|--(?:\s|$))")
MAX_SCAN_LINES = 40_000  # a longer file is not scanned from its start: each hunk starts in code


class Syntax(NamedTuple):
    line: tuple[str, ...]  # line-comment markers (one after whitespace or at the line start)
    block: tuple[tuple[str, str], ...]  # block comment (open, close)
    triple: bool  # Python triple-quoted strings
    backtick: bool  # a ` string that may span lines (JS templates, Go raw strings)


_HASH = Syntax(("#",), (), False, False)
_CLIKE = Syntax(("//",), (("/*", "*/"),), False, True)
_BY_EXT: dict[str, Syntax] = {
    **dict.fromkeys((".py", ".pyi"), Syntax(("#",), (), True, False)),
    **dict.fromkeys((".sh", ".bash", ".rb", ".yml", ".yaml", ".toml", ".conf", ".ini", ".env",
                     ".pl", ".r"), _HASH),
    **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".dart"), _CLIKE),
    **dict.fromkeys((".java", ".kt", ".kts", ".scala", ".cs", ".c", ".cc", ".cpp", ".cxx", ".h",
                     ".hpp", ".rs", ".swift", ".groovy"), Syntax(("//",), (("/*", "*/"),),
                                                                 False, False)),
    ".php": Syntax(("//", "#"), (("/*", "*/"),), False, False),
    **dict.fromkeys((".sql", ".lua"), Syntax(("--",), (("/*", "*/"),), False, False)),
    **dict.fromkeys((".html", ".htm", ".xml", ".svg", ".vue", ".cshtml", ".erb"),
                    Syntax((), (("<!--", "-->"),), False, False)),
    ".css": Syntax((), (("/*", "*/"),), False, False),
}
# an unknown extension reads every marker of the families above
_UNION = Syntax(("#", "//"), (("/*", "*/"), ("<!--", "-->")), True, False)

# the scanner's state between lines: None (code) or (closing delimiter, is_string)
State = tuple[str, bool] | None


def syntax_of(path: str) -> Syntax:
    dot = path.rfind(".")
    return _BY_EXT.get(path[dot:].lower(), _UNION) if dot >= 0 else _UNION


def scan_line(text: str, state: State, syn: Syntax) -> tuple[str, State]:
    """``(code, state at the end)`` of one line: no whitespace, no comment, each string literal
    reduced to ``""`` (a literal holding ``{`` or ``}`` is kept)."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if state is not None:
            close, is_string = state
            j = text.find(close, i)
            body = text[i:] if j < 0 else text[i:j]
            if is_string and ("{" in body or "}" in body):
                out.append(body)
            if j < 0:
                return "".join(out), state
            i, state = j + len(close), None
            continue
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if any(text.startswith(m, i) and (i == 0 or text[i - 1].isspace()) for m in syn.line):
            break  # the rest of the line is a comment
        block = next(((op, cl) for op, cl in syn.block if text.startswith(op, i)), None)
        if block is not None:
            i, state = i + len(block[0]), (block[1], False)
            continue
        if syn.triple and (text.startswith('"""', i) or text.startswith("'''", i)):
            out.append('""')
            i, state = i + 3, (text[i:i + 3], True)
            continue
        if c in "\"'" or (c == "`" and syn.backtick):
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            if j < n:  # a closed literal
                body = text[i + 1:j]
                out.append(text[i:j + 1] if ("{" in body or "}" in body) else '""')
                i = j + 1
            elif c == "`":  # a template literal that continues on the next lines
                out.append('""')
                i, state = i + 1, ("`", True)
            else:  # an unterminated quote is an ordinary character (an apostrophe, a lifetime)
                out.append(c)
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out), state


def _code(text: str, state: State, syn: Syntax) -> tuple[str, State]:
    """The code of a line for the comparison. A line that is nothing but one string literal (a
    docstring's opening line, a bare message on its own line) carries no code either."""
    code, end = scan_line(text, state, syn)
    if code == '""' or (state is None and _COMMENT_LEFTOVER.match(text.strip())):
        return "", end
    return code, end


class _Hunk:
    def __init__(self, paths: tuple[str | None, str | None], old: tuple[int, int],
                 new: tuple[int, int]) -> None:
        self.paths, self.old, self.new = paths, old, new
        self.rows: list[tuple[str, str, int, int]] = []  # tag, text, old number, new number
        self.old_code: dict[int, str] = {}
        self.new_code: dict[int, str] = {}
        self.no_code_change = False

    @property
    def added(self) -> dict[int, str]:
        return {n: t for tag, t, _o, n in self.rows if tag == "+"}

    @property
    def removed(self) -> dict[int, str]:
        return {o: t for tag, t, o, _n in self.rows if tag == "-"}

    @property
    def context(self) -> set[int]:
        return {n for tag, _t, _o, n in self.rows if tag == " "}


def _parse(diff: str) -> list[_Hunk]:
    paths: tuple[str | None, str | None] = (None, None)
    old_n = new_n = 0
    hunks: list[_Hunk] = []
    for raw in diff.splitlines():
        if raw.startswith("--- "):
            tail = raw[4:].split("\t", 1)[0]
            paths = (None if tail == "/dev/null" else tail.removeprefix("a/"), None)
            continue
        if raw.startswith("+++ "):
            tail = raw[4:].split("\t", 1)[0]
            paths = (paths[0], None if tail == "/dev/null" else tail.removeprefix("b/"))
            continue
        m = _HUNK.match(raw)
        if m:
            old_n, new_n = int(m.group(1)), int(m.group(3))
            hunks.append(_Hunk(paths, (old_n, int(m.group(2) or 1)),
                               (new_n, int(m.group(4) or 1))))
            continue
        if not hunks or not raw or raw[0] == "\\":
            continue
        tag, text = raw[0], raw[1:]
        if tag not in "+- ":
            continue
        hunks[-1].rows.append((tag, text, old_n, new_n))
        old_n += tag in "- "
        new_n += tag in "+ "
    return hunks


def _read_hunks(hunks: list[_Hunk], path: str, new_text: str | None) -> None:
    """Fill every hunk of ``path`` with the code of its old and new side and whether the two sides
    hold the same code (comments and string contents aside)."""
    syn = syntax_of(path)
    mine = [h for h in hunks if path in h.paths]
    lines = new_text.splitlines() if new_text is not None else None
    exact = (lines is not None and len(lines) <= MAX_SCAN_LINES
             and all(h.paths[1] == path for h in mine))
    old_state: State = None
    new_state: State = None
    pos = 0  # next unread line of the edited file (0-based)
    for h in mine:
        if exact and lines is not None:
            # the unchanged lines before the hunk read the same on both sides; each side's own
            # state carries over from the hunks before it
            upto = h.new[0] if h.new[1] == 0 else h.new[0] - 1
            for t in lines[pos:upto]:
                old_state = _code(t, old_state, syn)[1]
                new_state = _code(t, new_state, syn)[1]
            pos = upto + h.new[1]
        else:
            old_state = new_state = None
        for tag, text, o, n in h.rows:
            if tag in " -":
                h.old_code[o], old_state = _code(text, old_state, syn)
            if tag in " +":
                h.new_code[n], new_state = _code(text, new_state, syn)
        old_seq = [c for tag, _x, o, _n in h.rows if tag in " -" and (c := h.old_code[o])]
        new_seq = [c for tag, _x, _o, n in h.rows if tag in " +" and (c := h.new_code[n])]
        # context lines are part of the comparison: an added `/*` or `"""` that turns the code
        # below it into a comment changes what the file does, and so does reordering around one
        h.no_code_change = old_seq == new_seq


def changed_line_kind(diff: str, path: str, line: int, new_text: str | None = None) -> str:
    """What ``path:line`` is in the unified ``diff``: ``code`` (an added line, or a removed line's
    old number, of real code in a hunk that changes code), ``comment`` (a blank or comment line,
    or a hunk whose code is only reindented, re-commented, reflowed or whose only change is the
    content of a string literal), ``context`` (an unchanged line of a hunk) or ``none`` (not in
    the diff). ``line`` is read in the edited file's numbering (an added line), else as an
    old-file number (a removed line); a number that is both an unchanged line of the edited file
    and a removed old line is ``context`` (conservative). ``new_text`` is the edited file's text
    (the diff's new side): with it a hunk that starts inside a docstring or block comment is read
    correctly."""
    hunks = _parse(diff)
    _read_hunks(hunks, path, new_text)
    kind = "none"
    for h in hunks:
        if path not in h.paths:
            continue
        added, removed = h.added, h.removed
        if line in added:
            return "comment" if h.no_code_change or not h.new_code[line] else "code"
        if line in h.context:
            kind = "context"
        elif line in removed and kind != "context":
            kind = "comment" if h.no_code_change or not h.old_code[line] else "code"
    return kind


__all__ = ["MAX_SCAN_LINES", "Syntax", "changed_line_kind", "scan_line", "syntax_of"]
