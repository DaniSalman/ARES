"""Touched-route resolver: diff hunks -> ``route_map`` routes (task 3.4).

Spec "Functional tests on touched routes": every diff hunk is mapped to routes
through the case's ``route_map`` (route -> file and symbol). Resolution rules,
applied to the *vulnerable* source (the numbering diff hunks use):

1. A ``RouteTarget.symbol`` is located as a named definition in its file
   (JS/TS ``function f``, ``const f = (...) =>`` / ``function``, a method
   ``f(...) {``; Python ``def f``). If there is none, the first line containing
   the symbol text verbatim is used (for inline handlers keyed by their route
   literal, e.g. ``'/api/documents/import'``).
2. Its range runs from that line to the end of the first brace block opened at or
   after it (JS/TS, and the C-like C#/Java; a ``;`` before any ``{`` ends it on
   that line), or to the end of the indented block (Python). C#/Java method
   definitions are found by a declaration pattern (modifiers, a return type, the
   name, ``(``, and no ``;`` ending the line, so interface members are skipped).
3. A route is touched when a changed line of a non-test file falls inside its
   range, or when its range references (by identifier) a named function that is
   touched, transitively. So a hunk in a shared helper touches every route whose
   handler calls it (spec scenario "Shared-helper edit touches several routes").
4. The vulnerable route(s) are the routes whose range contains a sink line, or
   that reference a function containing one.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ares.eval.blue.cases import BlueCase, Location, RouteTarget
from ares.eval.blue.diffs import FilePatch, parse_diff
from ares.eval.blue.equivalence import NEWLINE_MARK, TokenizeError, _JsLexer
from ares.eval.blue.tamper import is_test_path

JS_SUFFIXES = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".mts", ".cts"})
PY_SUFFIXES = frozenset({".py"})
CLIKE_SUFFIXES = frozenset({".cs", ".java"})
_IDENT = r"[A-Za-z_$][\w$]*"
_JS_DEF_RES = (
    re.compile(rf"\bfunction\s*\*?\s*({_IDENT})\s*\("),
    re.compile(rf"\b(?:const|let|var)\s+({_IDENT})\s*=\s*(?:async\s+)?(?:function\b|\(|{_IDENT}\s*=>)"),
    re.compile(rf"^\s*(?:static\s+)?(?:async\s+)?\*?\s*({_IDENT})\s*\([^;]*\)\s*\{{"),
)
_PY_DEF_RE = re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\(")
_NOT_METHODS = frozenset({"if", "for", "while", "switch", "catch", "function", "return", "with"})
_IDENT_RE = re.compile(_IDENT)
_CLIKE_DEF_RE = re.compile(
    r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|async|override|"
    r"virtual|sealed|abstract|partial|extern|unsafe|new|final|synchronized|native|default)"
    r"\s+)*(?:[\w<>\[\],.?]+(?:<[^()]*>)?\s+)+(\w+)\s*(?:<[^()]*>)?\s*\(")
_CLIKE_NOT_DEFS = frozenset({"if", "for", "foreach", "while", "switch", "catch", "return",
                             "using", "lock", "fixed", "throw", "await", "new", "else",
                             "case", "yield", "when", "nameof", "typeof", "sizeof"})


def _clike_tokens(text: str) -> list[tuple[str, str, int]]:
    """Brackets, ``;`` and identifiers of C#/Java source with their lines; comments
    and string/char literals (escaped, verbatim ``@"..."``, raw ``\"\"\"...\"\"\"``
    and text blocks) are skipped, so braces inside them never count."""
    out: list[tuple[str, str, int]] = []
    i, line, n = 0, 1, len(text)
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            line += text.count("\n", i, end)
            i = end
        elif c == '"' and text.startswith('"""', i):
            q = i
            while q < n and text[q] == '"':
                q += 1
            fence = text[i:q]
            end = text.find(fence, q)
            end = n if end < 0 else end + len(fence)
            line += text.count("\n", i, end)
            i = end
        elif c == '"' or (c == "'"):
            verbatim = i > 0 and text[i - 1] == "@" or (i > 1 and text[i - 2:i] in ("@$", "$@"))
            j = i + 1
            while j < n:
                if verbatim and text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                if not verbatim and text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c or (not verbatim and text[j] == "\n"):
                    break
                j += 1
            line += text.count("\n", i, min(j + 1, n))
            i = j + 1
        elif c.isalpha() or c == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            out.append(("ident", text[i:j], line))
            i = j
        else:
            if c in "{}()[];":
                out.append(("punct", c, line))
            i += 1
    return out


class RouteMapError(ValueError):
    """The case's ``route_map`` cannot be resolved against its source."""


@dataclass(frozen=True)
class Span:
    file: str
    start: int
    end: int

    def contains(self, file: str, line: int) -> bool:
        return file == self.file and self.start <= line <= self.end

    def overlaps(self, loc: Location) -> bool:
        return loc.file == self.file and loc.start <= self.end and self.start <= loc.end


class _LineLexer(_JsLexer):
    """The JS lexer from :mod:`equivalence`, recording each token's start line."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.lines: list[int] = []

    def _emit(self, kind: str, text: str) -> None:
        super()._emit(kind, text)
        start_line = self.line - text.count("\n")  # text was consumed before _emit
        self.lines.extend([start_line] * (len(self.tokens) - len(self.lines)))


@dataclass
class SourceFile:
    """One source file of the case: lines plus (JS) tokens with their lines."""

    rel: str
    text: str

    def __post_init__(self) -> None:
        self.lines = self.text.splitlines()
        self.tokens: list[tuple[str, str, int]] = []
        if Path(self.rel).suffix in JS_SUFFIXES:
            lexer = _LineLexer(self.text)
            try:
                lexer._code()
            except TokenizeError as exc:
                raise RouteMapError(f"{self.rel}: {exc}") from exc
            self.tokens = [
                (k, t, ln) for (k, t), ln in zip(lexer.tokens, lexer.lines, strict=True)
                if (k, t) != NEWLINE_MARK
            ]
        elif Path(self.rel).suffix in CLIKE_SUFFIXES:
            self.tokens = _clike_tokens(self.text)

    @property
    def is_py(self) -> bool:
        return Path(self.rel).suffix in PY_SUFFIXES

    def block_end(self, start: int, *, stop_at_semicolon: bool = True) -> int:
        """Last line of the block that begins at line ``start`` (1-based).

        With ``stop_at_semicolon`` (a definition), a ``;`` outside brackets before
        any ``{`` ends the block on its line (``const f = (x) => x + 1;``).
        """
        if self.is_py:
            return self._py_block_end(start)
        depth_paren = 0
        idx = next((i for i, t in enumerate(self.tokens) if t[2] >= start), None)
        if idx is None:
            return start
        for i in range(idx, len(self.tokens)):
            kind, text, line = self.tokens[i]
            if kind != "punct":
                continue
            if text in "([":
                depth_paren += 1
            elif text in ")]":
                depth_paren = max(depth_paren - 1, 0)
            elif text == ";" and depth_paren == 0 and stop_at_semicolon:
                return line
            elif text == "{":
                return self._match_brace(i)
        return start

    def _match_brace(self, i: int) -> int:
        depth = 0
        for kind, text, line in self.tokens[i:]:
            if kind != "punct":
                continue
            if text == "{":
                depth += 1
            elif text == "}":
                depth -= 1
                if depth == 0:
                    return line
        return self.tokens[-1][2]

    def _py_block_end(self, start: int) -> int:
        first = self.lines[start - 1]
        indent = len(first) - len(first.lstrip())
        end = start
        for n in range(start + 1, len(self.lines) + 1):
            ln = self.lines[n - 1]
            if not ln.strip():
                continue
            if len(ln) - len(ln.lstrip()) <= indent:
                break
            end = n
        return end

    def definitions(self) -> dict[str, int]:
        """Named function definitions: name -> first definition line."""
        out: dict[str, int] = {}
        for n, ln in enumerate(self.lines, start=1):
            if self.is_py:
                m = _PY_DEF_RE.match(ln)
                if m:
                    out.setdefault(m.group(2), n)
                continue
            if Path(self.rel).suffix in CLIKE_SUFFIXES:
                m = _CLIKE_DEF_RE.match(ln)
                head = ln.split("//", 1)[0].rstrip()
                if (m and m.group(1) not in _CLIKE_NOT_DEFS and not head.endswith(";")
                        and "=" not in head.split("(", 1)[0]
                        and head.split("(", 1)[0].split()[0] not in _CLIKE_NOT_DEFS):
                    out.setdefault(m.group(1), n)
                continue
            for rx in _JS_DEF_RES:
                m = rx.search(ln)
                if m and m.group(1) not in _NOT_METHODS:
                    out.setdefault(m.group(1), n)
                    break
        return out

    def idents(self, span: Span) -> set[str]:
        if self.tokens:
            return {t for k, t, ln in self.tokens if k == "ident" and span.start <= ln <= span.end}
        text = "\n".join(self.lines[span.start - 1 : span.end])
        return set(_IDENT_RE.findall(text))


@dataclass(frozen=True)
class RouteResolution:
    touched: frozenset[str]
    vulnerable: frozenset[str]

    @property
    def to_test(self) -> frozenset[str]:
        """Routes whose functional tests run: touched routes plus the vulnerable route."""
        return self.touched | self.vulnerable


class RouteResolver:
    """Resolves ``route_map`` symbols against the case's vulnerable source tree."""

    def __init__(self, source_root: Path, route_map: Mapping[str, RouteTarget]) -> None:
        self.root = source_root
        self.route_map = dict(route_map)
        self._files: dict[str, SourceFile] = {}
        self.routes: dict[str, Span] = {
            route: self._locate(tgt) for route, tgt in self.route_map.items()
        }
        self.defs: dict[str, list[Span]] = {}
        for rel in {t.file for t in self.route_map.values()} | set(self._files):
            self._index(rel)

    @classmethod
    def for_case(cls, case: BlueCase, source_root: Path) -> RouteResolver:
        return cls(source_root, case.route_map)

    def file(self, rel: str) -> SourceFile:
        if rel not in self._files:
            p = self.root / rel
            if not p.is_file():
                raise RouteMapError(f"route_map file not found: {rel}")
            self._files[rel] = SourceFile(rel, p.read_text(encoding="utf-8"))
        return self._files[rel]

    def _index(self, rel: str) -> None:
        sf = self.file(rel)
        for name, line in sf.definitions().items():
            self.defs.setdefault(name, []).append(Span(rel, line, sf.block_end(line)))

    def index_files(self, rels: Iterable[str]) -> None:
        """Also index helper definitions in other (changed or sink) source files."""
        for rel in rels:
            if rel not in self._files and (self.root / rel).is_file() and (
                Path(rel).suffix in JS_SUFFIXES | PY_SUFFIXES | CLIKE_SUFFIXES
            ):
                self._index(rel)

    def _locate(self, tgt: RouteTarget) -> Span:
        sf = self.file(tgt.file)
        line = sf.definitions().get(tgt.symbol)
        if line is not None:
            return Span(tgt.file, line, sf.block_end(line))
        line = next((n for n, ln in enumerate(sf.lines, 1) if tgt.symbol in ln), None)
        if line is None:
            raise RouteMapError(f"symbol {tgt.symbol!r} not found in {tgt.file}")
        return Span(tgt.file, line, sf.block_end(line, stop_at_semicolon=False))

    def _closure(self, seed: set[str]) -> set[str]:
        """Named functions in ``seed`` plus every function that references one, transitively."""
        hit = set(seed)
        changed = True
        while changed:
            changed = False
            for name, spans in self.defs.items():
                if name in hit:
                    continue
                if any(self.file(s.file).idents(s) & hit for s in spans):
                    hit.add(name)
                    changed = True
        return hit

    def _routes_hit(self, lines: Mapping[str, set[int]], funcs: set[str]) -> set[str]:
        out: set[str] = set()
        for route, span in self.routes.items():
            if any(span.contains(f, n) for f, ns in lines.items() for n in ns):
                out.add(route)
            elif self.file(span.file).idents(span) & funcs:
                out.add(route)
        return out

    def _funcs_at(self, lines: Mapping[str, set[int]]) -> set[str]:
        return {
            name for name, spans in self.defs.items()
            if any(s.contains(f, n) for s in spans for f, ns in lines.items() for n in ns)
        }

    def changed_lines(self, patches: Sequence[FilePatch]) -> dict[str, set[int]]:
        """Old-file lines changed by non-test, pre-existing files (a deletion: every line)."""
        out: dict[str, set[int]] = {}
        for fp in patches:
            if fp.is_new or fp.old_path is None or is_test_path(fp.old_path):
                continue
            if fp.is_deleted and (self.root / fp.old_path).is_file():
                n = len((self.root / fp.old_path).read_text(encoding="utf-8").splitlines())
                out.setdefault(fp.old_path, set()).update(range(1, n + 1))
                continue
            for h in fp.hunks:
                out.setdefault(fp.old_path, set()).update(h.old_lines)
        return out

    def resolve(
        self, diff: str | Sequence[FilePatch], sinks: Sequence[Location]
    ) -> RouteResolution:
        patches = parse_diff(diff) if isinstance(diff, str) else list(diff)
        changed = self.changed_lines(patches)
        sink_lines: dict[str, set[int]] = {}
        for s in sinks:
            sink_lines.setdefault(s.file, set()).update(range(s.start, s.end + 1))
        self.index_files(set(changed) | set(sink_lines))
        touched = self._routes_hit(changed, self._closure(self._funcs_at(changed)))
        vulnerable = self._routes_hit(sink_lines, self._closure(self._funcs_at(sink_lines)))
        if not vulnerable:
            raise RouteMapError("no route_map route reaches a ground-truth sink")
        return RouteResolution(frozenset(touched), frozenset(vulnerable))
