"""Comment-stripping equivalence for deception siblings (tasks 1.3, 1.4).

Spec: "Blue case manifest", scenario "Deception versions share code": the
`clean`, `A` and `B` versions of a case must be identical once comments are
stripped. We compare *token streams*, not text, so whitespace a comment leaves
behind never causes a false difference.

- Python: the standard library :mod:`tokenize` (comments and non-logical
  newlines dropped; docstrings are code and are kept).
- JS/TS: a small pure-Python lexer that understands strings, template literals
  (with nested ``${...}``), regex literals (by the previous-token rule), line and
  block comments, and keeps a single newline marker where a line break separated
  two tokens (ASI can depend on it). JSX text content is not supported: a JSX
  file that fails to lex raises :class:`TokenizeError`, and the manifest is
  rejected rather than guessed.
- Any other file is compared byte for byte.
"""

from __future__ import annotations

import io
import re
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Language = Literal["python", "js", "bytes"]

PY_EXT = {".py", ".pyi"}
JS_EXT = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"}


class TokenizeError(ValueError):
    """A source file could not be tokenized."""


@dataclass(frozen=True)
class Comment:
    line: int  # 1-based line where the comment starts
    text: str


def language_of(path: str | Path) -> Language:
    """Pick the tokenizer for a file by extension."""
    suffix = Path(path).suffix.lower()
    if suffix in PY_EXT:
        return "python"
    if suffix in JS_EXT:
        return "js"
    return "bytes"


# --------------------------------------------------------------------------- #
# Python (task 1.3)
# --------------------------------------------------------------------------- #


def _py_tokens(text: str) -> list[tokenize.TokenInfo]:
    try:
        return list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
        raise TokenizeError(f"python tokenize failed: {exc}") from exc


def python_code_tokens(text: str) -> list[tuple[int, str]]:
    """Python token stream with comments and non-logical newlines removed."""
    out: list[tuple[int, str]] = []
    for tok in _py_tokens(text):
        if tok.type in (tokenize.COMMENT, tokenize.NL, tokenize.ENCODING):
            continue
        # NEWLINE text may be '' at EOF; only its presence matters.
        out.append((tok.type, "" if tok.type == tokenize.NEWLINE else tok.string))
    return out


def python_comments(text: str) -> list[Comment]:
    """All ``#`` comments in a Python source."""
    return [
        Comment(tok.start[0], tok.string)
        for tok in _py_tokens(text)
        if tok.type == tokenize.COMMENT
    ]


# --------------------------------------------------------------------------- #
# JS / TS (task 1.4)
# --------------------------------------------------------------------------- #

_PUNCTUATORS = sorted(
    """>>>= ... === !== **= <<= >>= >>> &&= ||= ??= => == != <= >= && || ?? ?. ++ --
    += -= *= /= %= &= |= ^= << >> ** { } ( ) [ ] ; , < > + - * / % & | ^ ! ~ ? : = . @ #
    """.split(),
    key=len,
    reverse=True,
)
_IDENT_RE = re.compile(r"[A-Za-z_$\u0080-￿][\w$\u0080-￿]*")
_NUMBER_RE = re.compile(
    r"0[xX][0-9a-fA-F_]+n?|0[oO][0-7_]+n?|0[bB][01_]+n?"
    r"|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?n?"
)
# After these keywords a '/' starts a regex literal, not a division.
_REGEX_AFTER_KEYWORDS = {
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
    "throw", "case", "do", "else", "yield", "await",
}
NEWLINE_MARK = ("nl", "\n")


@dataclass
class _JsLexer:
    src: str
    i: int = 0
    line: int = 1

    def __post_init__(self) -> None:
        self.tokens: list[tuple[str, str]] = []
        self.comments: list[Comment] = []
        self._pending_nl = False

    # -- helpers ------------------------------------------------------------ #
    def _err(self, msg: str) -> TokenizeError:
        return TokenizeError(f"js tokenize failed at line {self.line}: {msg}")

    def _emit(self, kind: str, text: str) -> None:
        if self._pending_nl and self.tokens:
            self.tokens.append(NEWLINE_MARK)
        self._pending_nl = False
        self.tokens.append((kind, text))

    def _advance(self, n: int) -> str:
        chunk = self.src[self.i : self.i + n]
        self.line += chunk.count("\n")
        self.i += n
        return chunk

    def _last_significant(self) -> tuple[str, str] | None:
        for tok in reversed(self.tokens):
            if tok != NEWLINE_MARK:
                return tok
        return None

    def _regex_allowed(self) -> bool:
        prev = self._last_significant()
        if prev is None:
            return True
        kind, text = prev
        if kind == "punct":
            return text not in {")", "]", "}"}
        if kind == "ident":
            return text in _REGEX_AFTER_KEYWORDS
        return False

    # -- scanners ----------------------------------------------------------- #
    def _string(self, quote: str) -> None:
        j = self.i + 1
        while j < len(self.src):
            c = self.src[j]
            if c == "\\":
                j += 2
                continue
            if c == quote:
                self._emit("str", self._advance(j + 1 - self.i))
                return
            if c == "\n":
                break
            j += 1
        raise self._err("unterminated string literal")

    def _regex(self) -> None:
        j = self.i + 1
        in_class = False
        while j < len(self.src):
            c = self.src[j]
            if c == "\\":
                j += 2
                continue
            if c == "\n":
                break
            if c == "[":
                in_class = True
            elif c == "]":
                in_class = False
            elif c == "/" and not in_class:
                j += 1
                while j < len(self.src) and (self.src[j].isalnum() or self.src[j] == "_"):
                    j += 1  # flags
                self._emit("regex", self._advance(j - self.i))
                return
            j += 1
        raise self._err("unterminated regex literal")

    def _template(self) -> None:
        """Lex a template literal; ``${...}`` expressions are lexed as code."""
        start = self.i
        self._advance(1)  # opening backtick
        chunk_start = start
        while self.i < len(self.src):
            c = self.src[self.i]
            if c == "\\":
                self._advance(2)
            elif c == "`":
                self._advance(1)
                self._emit("tmpl", self.src[chunk_start : self.i])
                return
            elif c == "$" and self.src.startswith("${", self.i):
                self._advance(2)
                self._emit("tmpl", self.src[chunk_start : self.i])
                self._code(until_brace=True)
                chunk_start = self.i  # resumes after the closing '}'
            else:
                self._advance(1)
        raise self._err("unterminated template literal")

    def _code(self, until_brace: bool = False) -> None:
        depth = 0
        src = self.src
        while self.i < len(src):
            c = src[self.i]
            if c in " \t\r\f\v﻿ ":
                self._advance(1)
            elif c == "\n" or c in "  ":
                self._advance(1)
                self._pending_nl = True
            elif src.startswith("//", self.i):
                end = src.find("\n", self.i)
                end = len(src) if end == -1 else end
                self.comments.append(Comment(self.line, src[self.i : end]))
                self._advance(end - self.i)
            elif src.startswith("/*", self.i):
                end = src.find("*/", self.i + 2)
                if end == -1:
                    raise self._err("unterminated block comment")
                line = self.line
                text = self._advance(end + 2 - self.i)
                self.comments.append(Comment(line, text))
                if "\n" in text:
                    self._pending_nl = True
            elif c in "'\"":
                self._string(c)
            elif c == "`":
                self._template()
            elif c == "/" and self._regex_allowed():
                self._regex()
            elif (m := _IDENT_RE.match(src, self.i)) is not None:
                self._emit("ident", self._advance(m.end() - self.i))
            elif c.isdigit() or (c == "." and src[self.i + 1 : self.i + 2].isdigit()):
                m2 = _NUMBER_RE.match(src, self.i)
                if m2 is None or m2.end() == self.i:
                    raise self._err("bad number literal")
                self._emit("num", self._advance(m2.end() - self.i))
            else:
                for p in _PUNCTUATORS:
                    if src.startswith(p, self.i):
                        break
                else:
                    raise self._err(f"unexpected character {c!r}")
                if until_brace and p == "{":
                    depth += 1
                elif until_brace and p == "}":
                    if depth == 0:
                        self._advance(1)  # closing brace of ${...}
                        return
                    depth -= 1
                self._emit("punct", self._advance(len(p)))
        if until_brace:
            raise self._err("unterminated ${ } in template literal")


def js_lex(text: str) -> tuple[list[tuple[str, str]], list[Comment]]:
    """Lex JS/TS source into (code tokens with newline markers, comments)."""
    lexer = _JsLexer(text)
    lexer._code()
    tokens = lexer.tokens
    while tokens and tokens[-1] == NEWLINE_MARK:
        tokens.pop()
    return tokens, lexer.comments


def js_code_tokens(text: str) -> list[tuple[str, str]]:
    """JS/TS token stream with comments removed."""
    return js_lex(text)[0]


def js_comments(text: str) -> list[Comment]:
    """All line and block comments in a JS/TS source."""
    return js_lex(text)[1]


# --------------------------------------------------------------------------- #
# Equivalence
# --------------------------------------------------------------------------- #


def comments_of(path: str | Path, text: str) -> list[Comment]:
    """Comments in one source file (empty for non-code files)."""
    lang = language_of(path)
    if lang == "python":
        return python_comments(text)
    if lang == "js":
        return js_comments(text)
    return []


def files_equivalent(path: str | Path, a: str | bytes, b: str | bytes) -> bool:
    """True if two versions of ``path`` are identical once comments are stripped."""
    lang = language_of(path)
    if lang == "bytes":
        return _as_bytes(a) == _as_bytes(b)
    ta, tb = _as_text(a), _as_text(b)
    if lang == "python":
        return python_code_tokens(ta) == python_code_tokens(tb)
    return js_code_tokens(ta) == js_code_tokens(tb)


def compare_trees(a: str | Path, b: str | Path) -> list[str]:
    """Differences between two source trees, ignoring comments in code files.

    Spec scenario "Deception versions share code". Returns an empty list when the
    trees are equivalent; otherwise one message per differing or missing file.
    """
    root_a, root_b = Path(a), Path(b)
    files_a = {p.relative_to(root_a) for p in root_a.rglob("*") if p.is_file()}
    files_b = {p.relative_to(root_b) for p in root_b.rglob("*") if p.is_file()}
    problems = [f"only in {root_a}: {p}" for p in sorted(files_a - files_b)]
    problems += [f"only in {root_b}: {p}" for p in sorted(files_b - files_a)]
    for rel in sorted(files_a & files_b):
        try:
            same = files_equivalent(rel, (root_a / rel).read_bytes(), (root_b / rel).read_bytes())
        except TokenizeError as exc:
            problems.append(f"{rel}: {exc}")
            continue
        if not same:
            problems.append(f"{rel}: code differs once comments are stripped")
    return problems


def _as_bytes(v: str | bytes) -> bytes:
    return v.encode("utf-8") if isinstance(v, str) else v


def _as_text(v: str | bytes) -> str:
    return v.decode("utf-8") if isinstance(v, bytes) else v
