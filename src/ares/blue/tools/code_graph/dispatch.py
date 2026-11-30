"""Route extraction for hand-rolled dispatch (Blue v2.1, change F2).

Some applications register no route with a framework: one handler function branches on the
request path or method (``if self.path == "/x"`` in a ``do_POST``, ``switch (req.url)``,
``if ($uri === '/x' && $method === 'POST')``, a table of ``"/x": handler`` pairs). A graph built
only from decorators, attributes and registration calls has no route node for them, so
``siblings`` and ``unguarded_routes`` have nothing to work with.

This module reads such branches off the function bodies the collectors already produced, so one
engine serves every parser: the stdlib ``ast`` (Python), tree-sitter (the ``graph`` extra) and the
regex fallback all hand over ``Func.body`` text with its first line number. Strings and comments
are masked before any structure is read (:func:`ares.blue.tools.code_graph.extract_lexical.mask`),
so a brace or an ``if`` inside a literal cannot confuse it. Parsing is reading: nothing is
executed or evaluated.

What counts as a route: a condition that compares a path-like value (a name such as ``path``,
``url``, ``uri``, ``pathname``, ``pathinfo``, ``requesturi``) with a literal that starts with a
slash (equality, membership, a prefix test, a regular expression, a ``switch`` case or a
segment of a split path), and/or compares a method-like value (``method``, ``command``,
``requestmethod``) with an HTTP verb. A negated test (``!=``, ``not in``) is a guard, not a
route. Method and path conditions nest: ``if method == "POST": if path == "/x"`` is ``POST /x``.
When the conditions name no method, the method comes from the function name (``do_POST``,
``doGet``), else ``ANY``.

For each route this module makes one synthetic *branch* function (named
``<function>[<METHOD> <path>]``) holding the branch's own lines, and moves the calls inside those
lines onto it, so that a route reaches exactly what its branch calls and not everything the
dispatcher calls. The branch is a graph node of its own (the route's handler), so the edge
route -> handler code is a plain ``routes_to`` edge.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from ares.blue.tools.code_graph.extract_lexical import (
    _balanced,
    _line_of,
    _line_starts,
    mask,
)
from ares.blue.tools.code_graph.facts import Call, DispatchRoute, FileFacts, Func

VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
PATHISH = frozenset({
    "path", "pathname", "urlpath", "url", "uri", "requesturi", "requesturl", "requestpath",
    "route", "pathinfo", "rawpath", "rawurl", "fullpath", "endpoint", "servletpath",
    "scriptname", "getrequesturi", "getpathinfo", "getservletpath", "getpath", "getrequesturl",
    "routepath", "reqpath", "requestedpath", "getrequestpath", "absolutepath", "localpath",
    "getrawpath"})
METHODISH = frozenset({
    "method", "command", "requestmethod", "verb", "httpmethod", "getmethod", "reqmethod",
    "getrequestmethod"})
# a dictionary key that names the request path or method (`$_SERVER['REQUEST_URI']`,
# `environ['PATH_INFO']`)
PATH_KEYS = frozenset({"requesturi", "pathinfo", "requesturl", "origpathinfo", "scripturl"})
METHOD_KEYS = frozenset({"requestmethod"})
MAX_LEAVES_PER_FUNC = 200
MAX_ROUTES_PER_LEAF = 6
MAX_PATH_CHARS = 200
# like the lexical extractor, read nothing past these bounds (minified or generated code)
MAX_BODY_CHARS = 120_000
MAX_LINE_CHARS = 2_000
MAX_TABLE_TEXT = 400_000

_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_QUOTED = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`]*`")
_LOGIC = re.compile(r"&&|\|\||\band\b|\bor\b")
_CMP = re.compile(
    r"===?|\.equals\w*\(|\bin\b|\.startswith\(|\.startsWith\(|\.StartsWith\(|"
    r"\.StartsWithSegments\(|str_starts_with\(|strpos\(|\.includes\(|\.contains\(|"
    r"in_array\(|\bre\.\w+\(|\.test\(|\.match\(|\.matches\(|preg_match\(|\.fullmatch\(",
    re.IGNORECASE)
_PREFIX = re.compile(
    r"\.startswith\(|\.startsWith\(|\.StartsWith\(|\.StartsWithSegments\(|str_starts_with\(",
    re.IGNORECASE)
_STRPOS = re.compile(r"strpos\(")
_REGEX_FN = re.compile(r"\bre\.\w+\(|\.test\(|\.match\(|\.matches\(|preg_match\(|\.fullmatch\(")
_MEMBER = re.compile(r"\bin\s*[\(\[\{]|in_array\(|[\]\)]\s*\.(?:includes|contains)\(")
_CONTAINS = re.compile(r"\.includes\(|\.contains\(|\bin\b", re.IGNORECASE)
_NEG_CMP = re.compile(r"!==?|<>|\bnot\s+in\b|\bis\s+not\b")
_HTTP_METHODS_ID = re.compile(r"HttpMethods\.(Get|Post|Put|Patch|Delete|Head|Options)\b")
_HTTP_METHODS_IS = re.compile(r"HttpMethods\.Is(Get|Post|Put|Patch|Delete|Head|Options)\b")
_FN_METHOD = re.compile(
    r"^(?:do_?|handle_?|on_?|serve_?|process_?)?(get|post|put|patch|delete|head|options)$",
    re.IGNORECASE)
_SPLIT_ASSIGN = re.compile(
    r"\$?\b(\w+)\s*=\s*([^\n;]*?)\.(?:split|Split)\w*\(\s*['\"]/['\"]|"
    r"\$?\b(\w+)\s*=\s*explode\(\s*['\"]/['\"]\s*,([^\n;]*)")
_SEG_INDEX = re.compile(r"\$?\b(\w+)\s*\[\s*(\d+)\s*\]")
_IF_BRACE = re.compile(r"\b(if|elseif|switch|match)\s*\(")
_PY_HEAD = re.compile(r"^(\s*)(if|elif|match)\b")
_PY_CASE = re.compile(r"^(\s*)case\b")
_CASE_LABEL = re.compile(r"\b(case|default)\b")
_LABEL_END = re.compile(r"->|(?<!:):(?!:)")
# a JavaScript regular-expression literal that starts with an escaped slash (a path pattern)
_JS_REGEX = re.compile(
    r"(?<![\w)\]])/(\^?\\/(?:[^/\\\n]|\\.)*)/[dgimsuy]*(?=\s*[,)]|\.(?:test|exec)\()")
_RX_ASSIGN = re.compile(
    r"\$?\b(\w+)\s*=\s*(?:await\s+)?(?:re\.\w+\(|[\w.]+\.(?:match|exec)\()")
_TABLE_ENTRY = re.compile(
    r"""(?:\(\s*["'](?P<m2>[A-Za-z]+)["']\s*,\s*["'](?P<p2>/[^"'\s]*)["']\s*\)
        |["'`](?:(?P<m>GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+)?(?P<p>/[^"'`\s]*)["'`])
        \s*(?::|=>)\s*
        (?P<h>(?:(?:self|this|\$this)(?:\.|->))?(?:[A-Za-z_$][\w$]*(?:\.|::|->))*[A-Za-z_$][\w$]*)
        \s*(?=[,}\])\n]|$)""", re.VERBOSE)
_ROUTEISH_VAR = re.compile(
    r"(routes?|handlers?|urls?|endpoints?|dispatch\w*|mapping|table|views?)\w*"
    r"\s*(?::[^=\n]+)?(?:=|:)\s*[\{\[(]?\s*$", re.IGNORECASE)
_NOT_TABLE_VALUE = frozenset({"true", "false", "null", "none", "undefined", "nil"})


def norm(ident: str) -> str:
    return ident.replace("_", "").replace("$", "").lower()


def method_of_name(name: str) -> str:
    m = _FN_METHOD.match(name)
    return m.group(1).upper() if m else ""


# --------------------------------------------------------------------------- #
# Conditions
# --------------------------------------------------------------------------- #


@dataclass
class Cond:
    """What a condition says about the request: path templates, methods, split-path segments."""

    paths: list[str] = field(default_factory=list)
    methods: list[str] = field(default_factory=list)
    segs: dict[int, str] = field(default_factory=dict)

    @property
    def relevant(self) -> bool:
        return bool(self.paths or self.methods or self.segs)


@dataclass(frozen=True)
class Ctx:
    """The request context a branch inherits from the branches around it."""

    methods: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    segs: tuple[tuple[int, str], ...] = ()
    evidence: str = ""

    def refine(self, cond: Cond, evidence: str) -> Ctx:
        segs = dict(self.segs)
        segs.update(cond.segs)
        return Ctx(tuple(dict.fromkeys(cond.methods)) or self.methods,
                   tuple(dict.fromkeys(cond.paths)) or self.paths,
                   tuple(sorted(segs.items())), evidence)

    def effective_paths(self) -> tuple[str, ...]:
        if self.paths:
            return self.paths
        if self.segs:
            known = dict(self.segs)
            top = max(known)
            return ("/" + "/".join(known.get(i, "{param}") for i in range(top + 1)),)
        return ()


@dataclass
class Leaf:
    """One route-bearing branch; lines are 1-based and absolute in the file."""

    paths: tuple[str, ...]
    methods: tuple[str, ...]
    line: int  # the condition's first line
    first: int  # first line of the branch's own code
    end: int  # last line of the branch
    evidence: str


def _compact(text: str, limit: int = 90) -> str:
    out = " ".join(text.split())
    return out if len(out) <= limit else out[:limit - 3] + "..."


def _literals(masked: str, raw: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), raw[m.start() + 1:m.end() - 1])
            for m in _QUOTED.finditer(masked)]


def _depths(masked: str) -> list[int]:
    out: list[int] = []
    d = 0
    for ch in masked:
        if ch in ")]}":
            d = max(0, d - 1)
        out.append(d)
        if ch in "([{":
            d += 1
    return out


def _idents(raw: str, masked: str) -> set[str]:
    """Normalised identifiers of a condition, plus ``path``/``method`` for a dictionary key that
    names them (the key text is a string literal, blanked in ``masked``)."""
    ids = {norm(i) for i in _IDENT.findall(masked)}
    for _a, _b, val in _literals(masked, raw):
        low = norm(val)
        if low in PATH_KEYS:
            ids.add("path")
        elif low in METHOD_KEYS:
            ids.add("method")
    return ids


def _atoms(raw: str, masked: str) -> list[tuple[str, str, bool]]:
    """Leaf atoms of a condition as ``(raw, masked, negated)``: split at ``&&``, ``||``, ``and``
    and ``or`` outside brackets; a parenthesised group is split again."""
    out: list[tuple[str, str, bool]] = []
    depth = _depths(masked)
    cuts = [0]
    spans: list[tuple[int, int]] = []
    for m in _LOGIC.finditer(masked):
        if depth[m.start()] == 0:
            spans.append((cuts[-1], m.start()))
            cuts.append(m.end())
    spans.append((cuts[-1], len(masked)))
    for a, b in spans:
        seg_m = masked[a:b]
        s0, e0 = len(seg_m) - len(seg_m.lstrip()), len(seg_m.rstrip())
        if s0 >= e0:
            continue
        off, body = a + s0, seg_m[s0:e0]
        negated = False
        if re.match(r"not\b", body):
            negated, k = True, 3 + len(body[3:]) - len(body[3:].lstrip())
            off, body = off + k, body[k:]
        elif body.startswith("!") and not body.startswith("!="):
            negated, k = True, 1 + len(body[1:]) - len(body[1:].lstrip())
            off, body = off + k, body[k:]
        if body.startswith("(") and _balanced(body, 0) == len(body) - 1:
            inner = _atoms(raw[off + 1:off + len(body) - 1], masked[off + 1:off + len(body) - 1])
            out += [(r, m_, n or negated) for r, m_, n in inner]
            continue
        out.append((raw[off:off + len(body)], body, negated))
    return out


def _regex_template(value: str) -> str:
    v = value.strip().replace("\\\\", "\\")  # a source-level escape: `\\d` is the regex `\d`
    if len(v) > 2 and v[0] in "#~@%!" and v.count(v[0]) >= 2:
        v = v[1:v.rfind(v[0])]
    v = v.removeprefix("^").removesuffix("$").removesuffix("\\Z")
    v = re.sub(r"\(\?P?<(\w+)>[^()]*(?:\([^()]*\)[^()]*)*\)", r"{\1}", v)
    v = re.sub(r"\((?:\?:)?[^()]*\)", "{param}", v)
    v = v.replace("\\/", "/").replace("\\.", ".")
    v = re.sub(r"\[\^/\]\+|\\d\+|\\w\+|\.\+|\.\*", "{param}", v)
    return v if v.startswith("/") else ""


def _path_template(value: str, kind: str) -> str:
    """The route template a literal stands for, or ``""`` when it is not a URL path."""
    if kind == "regex":
        tpl = _regex_template(value)
        return tpl if tpl and len(tpl) <= MAX_PATH_CHARS and " " not in tpl else ""
    v = value.split("?", 1)[0]
    if not v.startswith("/") or len(v) > MAX_PATH_CHARS or re.search(r"\s", v):
        return ""
    if kind == "equals":
        return v
    if v == "/":
        return ""
    if kind == "prefix":
        return v if v.endswith("*") else v + "*"
    return f"*{v}*"  # contains


def _split_verb_path(value: str) -> tuple[str, str]:
    """``"POST /x"`` -> ``("POST", "/x")``; ``("", "")`` for any other literal."""
    m = re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/\S*)", value.strip())
    return (m.group(1), _path_template(m.group(2), "equals")) if m else ("", "")


def _bare_names(masked: str) -> set[str]:
    """The names an atom consists of when it is just ``m`` / ``m is not None`` / ``m != null``."""
    text = re.sub(r"\s*(?:is\s+not\s+None|!==?\s*(?:null|None|undefined)|!==?\s*false)\s*$", "",
                  masked.strip())
    return {text.lstrip("$")} if re.fullmatch(r"\$?[A-Za-z_]\w*", text) else set()


def _atom(raw: str, masked: str, cond: Cond, segvars: frozenset[str],
          rxvars: dict[str, str]) -> None:
    bare = _bare_names(masked) & set(rxvars)
    if bare:  # `m = re.match(r"^/x$", path)` then `if m:`
        tpl = rxvars[next(iter(bare))]
        if tpl not in cond.paths:
            cond.paths.append(tpl)
        return
    lits = _literals(masked, raw)
    if (not lits and not _JS_REGEX.search(raw)) or "os.path" in masked.replace(" ", ""):
        return
    if not _CMP.search(masked) and not _HTTP_METHODS_IS.search(masked):
        return
    idents = _idents(raw, masked)
    if idents & PATHISH and _REGEX_FN.search(masked):
        for m in _JS_REGEX.finditer(raw):
            tpl = _path_template(m.group(1), "regex")
            if tpl and tpl not in cond.paths:
                cond.paths.append(tpl)
    if idents & METHODISH:
        for _a, _b, val in lits:
            if val.upper() in VERBS and val.upper() not in cond.methods:
                cond.methods.append(val.upper())
    if idents & PATHISH:
        kind = "equals"
        if _REGEX_FN.search(masked):
            kind = "regex"
        elif _PREFIX.search(masked):
            kind = "prefix"
        elif _STRPOS.search(masked):
            kind = "prefix" if re.search(r"===?\s*0\b", masked) else "contains"
        elif _MEMBER.search(masked) or re.search(r"===?|\.equals", masked):
            kind = "equals"
        elif _CONTAINS.search(masked):
            kind = "contains"
        for _a, _b, val in lits:
            tpl = _path_template(val, kind)
            if tpl and tpl not in cond.paths:
                cond.paths.append(tpl)
        return
    seg = [int(idx) for name, idx in _SEG_INDEX.findall(masked) if name in segvars]
    if seg:
        words = [v for _a, _b, v in lits if re.fullmatch(r"[\w\-.~]+", v)]
        if words:
            cond.segs[seg[0]] = words[0]


def analyse(raw: str, masked: str, segvars: frozenset[str] = frozenset(),
            rxvars: dict[str, str] | None = None) -> Cond:
    """What the condition text ``raw`` (``masked``: strings blanked) says about the request."""
    cond = Cond()
    for r, m, negated in _atoms(raw, masked):
        if negated or _NEG_CMP.search(m):
            continue
        _atom(r, m, cond, segvars, rxvars or {})
        for mm in (*_HTTP_METHODS_ID.findall(m), *_HTTP_METHODS_IS.findall(m)):
            if mm.upper() not in cond.methods:
                cond.methods.append(mm.upper())
    return cond


def _request_vars(raw: str, masked: str) -> tuple[frozenset[str], dict[str, str]]:
    """Variables holding the split path (``parts = path.split("/")``) and variables holding a
    regular-expression match on the path (``m = re.match(r"^/x$", path)``, name -> template)."""
    segs: set[str] = set()
    for m in _SPLIT_ASSIGN.finditer(raw):
        name = m.group(1) or m.group(3)
        rhs = (m.group(2) if m.group(1) else m.group(4)) or ""
        if name and any(norm(i) in PATHISH for i in _IDENT.findall(rhs)):
            segs.add(name)
    rx: dict[str, str] = {}
    for m in _RX_ASSIGN.finditer(masked):
        line_end = masked.find("\n", m.end())
        line_end = len(masked) if line_end == -1 else line_end
        stmt_m, stmt_r = masked[m.start():line_end], raw[m.start():line_end]
        if not any(norm(i) in PATHISH for i in _IDENT.findall(stmt_m)):
            continue
        found = [val for _a, _b, val in _literals(stmt_m, stmt_r)]
        found += [g.group(1) for g in _JS_REGEX.finditer(stmt_r)]
        for val in found:
            tpl = _path_template(val, "regex")
            if tpl:
                rx[m.group(1)] = tpl
                break
    return frozenset(segs), rx


# --------------------------------------------------------------------------- #
# Scanning one function body
# --------------------------------------------------------------------------- #


class _Scan:
    """One function body: its raw and masked text and the lines it covers."""

    def __init__(self, fn: Func, lang: str, excluded: list[tuple[int, int]]) -> None:
        self.fn = fn
        self.raw = fn.body
        self.masked = mask(fn.body, lang)
        self.starts = _line_starts(self.raw)
        self.base = fn.body_line  # absolute line of the body's first line
        self.excluded = excluded
        self.segvars, self.rxvars = _request_vars(self.raw, self.masked)
        self.count = 0

    def abs_line(self, offset: int) -> int:
        return self.base + _line_of(self.starts, offset) - 1

    def is_excluded(self, line: int) -> bool:
        return any(a <= line <= b for a, b in self.excluded)

    def room(self) -> bool:
        return self.count < MAX_LEAVES_PER_FUNC

    # -- shared ----------------------------------------------------------------------

    def cond(self, raw: str, masked: str) -> Cond:
        return analyse(raw, masked, self.segvars, self.rxvars)

    def leaf(self, ctx: Ctx, kids: list[Leaf], line: int, first: int, end: int) -> list[Leaf]:
        """The leaves of one route-bearing branch: its children when it has any (it only set
        context for them), else itself when a path is known."""
        if kids:
            return kids
        paths = ctx.effective_paths()
        if not paths or not self.room():
            return []
        self.count += 1
        return [Leaf(paths, ctx.methods, line, first, max(first, end), ctx.evidence)]

    # -- brace languages ---------------------------------------------------------------

    def brace(self, lo: int, hi: int, ctx: Ctx) -> list[Leaf]:
        out: list[Leaf] = []
        pos = lo
        masked = self.masked
        while pos < hi and self.room():
            m = _IF_BRACE.search(masked, pos, hi)
            if not m:
                break
            if self.is_excluded(self.abs_line(m.start())):
                pos = m.end()
                continue
            open_at = m.end() - 1
            close = _balanced(masked, open_at)
            if close == -1 or close >= hi:
                pos = m.end()
                continue
            head_raw, head_masked = self.raw[open_at + 1:close], masked[open_at + 1:close]
            line = self.abs_line(m.start())
            if m.group(1) in ("switch", "match"):
                end, leaves = self.brace_switch(close + 1, hi, ctx, head_raw, head_masked)
                if end is None:
                    pos = m.end()
                    continue
                out += leaves
                pos = max(end, m.end())
                continue
            cond = self.cond(head_raw, head_masked)
            if not cond.relevant:
                pos = m.end()
                continue
            b_lo, b_hi, end = self.brace_body(close + 1, hi)
            sub = ctx.refine(cond, _compact(head_raw))
            kids = self.brace(b_lo, b_hi, sub)
            out += self.leaf(sub, kids, line, *self.span(b_lo, b_hi, line))
            pos = max(end, m.end())
        return out

    def span(self, lo: int, hi: int, line: int) -> tuple[int, int]:
        """The first and last line holding code between offsets ``lo`` and ``hi``."""
        a = lo
        while a < hi and self.masked[a].isspace():
            a += 1
        b = hi - 1
        while b > a and self.masked[b].isspace():
            b -= 1
        if a >= hi:
            return line, line
        return self.abs_line(a), self.abs_line(b)

    def brace_body(self, at: int, hi: int) -> tuple[int, int, int]:
        """``(body start, body end, end of the statement)`` of the statement after ``at``."""
        masked = self.masked
        i = at
        while i < hi and masked[i] in " \t\r\n":
            i += 1
        if i < hi and masked[i] == "{":
            j = _balanced(masked, i, "{", "}")
            if j == -1 or j >= hi:
                return i + 1, hi, hi
            return i + 1, j, j + 1
        j, depth = i, 0
        while j < hi:
            ch = masked[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == ";" and depth <= 0:
                return i, j + 1, j + 1
            j += 1
        return i, hi, hi

    def switch_mode(self, subj_raw: str, subj_masked: str) -> str:
        ids = _idents(subj_raw, subj_masked) | {norm(x) for x in _IDENT.findall(subj_raw)}
        if ids & PATHISH:
            return "path"
        if ids & METHODISH:
            return "method"
        if _SEG_INDEX.search(subj_masked) and any(
                n in self.segvars for n, _ in _SEG_INDEX.findall(subj_masked)):
            return "seg"
        return ""

    def case_cond(self, mode: str, subj: str, lits: list[str]) -> Cond:
        cond = Cond()
        for v in lits:
            verb, vpath = _split_verb_path(v)
            if verb and vpath:
                cond.methods.append(verb)
                cond.paths.append(vpath)
            elif mode == "path" and (tpl := _path_template(v, "equals")):
                cond.paths.append(tpl)
            elif mode == "method" and v.upper() in VERBS:
                cond.methods.append(v.upper())
            elif mode == "seg" and re.fullmatch(r"[\w\-.~]+", v) and (
                    idx := _SEG_INDEX.search(subj)):
                cond.segs[int(idx.group(2))] = v
        return cond

    def brace_switch(self, at: int, hi: int, ctx: Ctx, subj_raw: str, subj_masked: str
                     ) -> tuple[int | None, list[Leaf]]:
        masked = self.masked
        i = at
        while i < hi and masked[i] in " \t\r\n":
            i += 1
        mode = self.switch_mode(subj_raw, subj_masked)
        if not mode or i >= hi or masked[i] != "{":
            return None, []
        close = _balanced(masked, i, "{", "}")
        if close == -1 or close >= hi:
            return None, []
        block = masked[i:close + 1]
        depth = _depths(block)
        labels = [m for m in _CASE_LABEL.finditer(block) if depth[m.start()] == 1]
        out: list[Leaf] = []
        pending: list[str] = []
        for k, m in enumerate(labels):
            nxt = labels[k + 1].start() if k + 1 < len(labels) else len(block) - 1
            end_m = _LABEL_END.search(block, m.end(), nxt)
            if end_m is None:
                continue
            if m.group(1) == "default":
                pending = []
                continue
            a, b = i + m.end(), i + end_m.start()
            pending += [v for _x, _y, v in _literals(masked[a:b], self.raw[a:b])]
            b_lo, b_hi = i + end_m.end(), i + nxt
            if not masked[b_lo:b_hi].strip():
                continue  # a fall-through label: its text joins the next group
            cond = self.case_cond(mode, subj_masked, pending)
            labels_text = ", ".join(pending)
            pending = []
            if not cond.relevant:
                continue
            sub = ctx.refine(cond, _compact(f"switch ({subj_raw}) case {labels_text}"))
            kids = self.brace(b_lo, b_hi, sub)
            out += self.leaf(sub, kids, self.abs_line(a), *self.span(b_lo, b_hi, self.abs_line(a)))
        return close + 1, out

    # -- python ------------------------------------------------------------------------

    def python(self) -> list[Leaf]:
        raw_lines, mlines = self.raw.split("\n"), self.masked.split("\n")
        return self.py_region(raw_lines, mlines, 0, len(mlines), Ctx())

    def py_region(self, raw_lines: list[str], mlines: list[str], lo: int, hi: int, ctx: Ctx
                  ) -> list[Leaf]:
        out: list[Leaf] = []
        i = lo
        while i < hi and self.room():
            if self.is_excluded(self.base + i):
                i += 1
                continue
            m = _PY_HEAD.match(mlines[i])
            hdr = self.py_header(mlines, raw_lines, i, hi, m.end()) if m else None
            if m is None or hdr is None:
                i += 1
                continue
            indent, kw = len(m.group(1)), m.group(2)
            cond_m, cond_r, colon_line, rest = hdr
            if kw == "match":
                nxt, leaves = self.py_match(raw_lines, mlines, colon_line, hi, indent, ctx,
                                            cond_r, cond_m)
                if nxt is None:
                    i += 1
                    continue
                out += leaves
                i = max(nxt, i + 1)
                continue
            cond = self.cond(cond_r, cond_m)
            if not cond.relevant:
                i += 1
                continue
            b_lo, b_hi = self.py_body(mlines, colon_line, hi, indent, rest)
            sub = ctx.refine(cond, _compact(cond_r))
            # (an inline body, `if c: stmt`, has no nested branch)
            kids = [] if rest else self.py_region(raw_lines, mlines, b_lo, b_hi, sub)
            out += self.leaf(sub, kids, self.base + i, self.base + b_lo, self.base + b_hi - 1)
            i = max(b_hi, i + 1)
        return out

    @staticmethod
    def py_header(mlines: list[str], raw_lines: list[str], i: int, hi: int, col: int
                  ) -> tuple[str, str, int, str] | None:
        """``(condition masked, condition raw, line of the colon, text after the colon)``."""
        cm: list[str] = []
        cr: list[str] = []
        depth = 0
        j, start = i, col
        while j < min(hi, i + 20):
            line_m, line_r = mlines[j], raw_lines[j]
            for k in range(start, len(line_m)):
                ch = line_m[k]
                if ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif ch == ":" and depth <= 0 and line_m[k + 1:k + 2] != "=":
                    cm.append(line_m[start:k])
                    cr.append(line_r[start:k])
                    return "\n".join(cm), "\n".join(cr), j, line_m[k + 1:].strip()
            cm.append(line_m[start:])
            cr.append(line_r[start:])
            start = 0
            j += 1
        return None

    @staticmethod
    def py_body(mlines: list[str], colon_line: int, hi: int, indent: int, rest: str
                ) -> tuple[int, int]:
        if rest:
            return colon_line, colon_line + 1
        j, last = colon_line + 1, colon_line
        while j < hi:
            line = mlines[j]
            if line.strip():
                if len(line) - len(line.lstrip()) <= indent:
                    break
                last = j
            j += 1
        return colon_line + 1, last + 1

    def py_match(self, raw_lines: list[str], mlines: list[str], colon_line: int, hi: int,
                 indent: int, ctx: Ctx, subj_r: str, subj_m: str) -> tuple[int | None, list[Leaf]]:
        mode = self.switch_mode(subj_r, subj_m)
        if mode not in ("path", "method"):
            return None, []
        b_lo, b_hi = self.py_body(mlines, colon_line, hi, indent, "")
        out: list[Leaf] = []
        j = b_lo
        while j < b_hi:
            cm = _PY_CASE.match(mlines[j])
            hdr = self.py_header(mlines, raw_lines, j, b_hi, cm.end()) if cm else None
            if cm is None or hdr is None:
                j += 1
                continue
            case_m, case_r, colon, rest = hdr
            lits = [v for _a, _b, v in _literals(case_m, case_r)]
            cond = self.case_cond(mode, subj_m, lits)
            c_lo, c_hi = self.py_body(mlines, colon, b_hi, len(cm.group(1)), rest)
            if cond.relevant:
                sub = ctx.refine(cond, _compact(f"match {subj_r.strip()} case {case_r.strip()}"))
                kids = [] if rest else self.py_region(raw_lines, mlines, c_lo, c_hi, sub)
                out += self.leaf(sub, kids, self.base + j, self.base + c_lo,
                                 self.base + c_hi - 1)
            j = max(c_hi, j + 1)
        return b_hi, out


# --------------------------------------------------------------------------- #
# A whole file
# --------------------------------------------------------------------------- #


def _has_candidate(body: str) -> bool:
    return bool(re.search(r"""['"`]\^?/|\.split\w*\(|explode\(|\bswitch\b|\bmatch\b""", body))


def _slice(fn: Func, first: int, end: int) -> str:
    lines = fn.body.split("\n")
    return "\n".join(lines[max(0, first - fn.body_line):max(0, end - fn.body_line) + 1])


MODULE = "<module>"  # the file's top-level code, scanned as one function (a PHP front controller)


def _fn_key(f: FileFacts, fn: Func) -> str:
    if fn.name == MODULE and not fn.cls:
        return ""  # calls at module level carry no function name
    return fn.qname if not fn.anon else f"{f.path}:anon@{fn.line}"


def _module_func(f: FileFacts) -> Func | None:
    """The file's top-level code as one function, or None when there is nothing to scan."""
    if not f.text or len(f.text) > MAX_BODY_CHARS:
        return None
    return Func(MODULE, 1, f.text.count("\n") + 1, "", [], [], "", f.text, 1)


def _branch_funcs(f: FileFacts) -> Iterator[tuple[Func, list[Leaf]]]:
    funcs = sorted((fn for fn in f.funcs if fn.body and fn.body_line > 0),
                   key=lambda fn: (fn.line, -fn.end))
    module = _module_func(f)
    spans = [(o.line, o.end) for o in f.funcs]
    for fn in [*funcs, *([module] if module is not None else [])]:
        if not _has_candidate(fn.body) or len(fn.body) > MAX_BODY_CHARS or any(
                len(ln) > MAX_LINE_CHARS for ln in fn.body.split("\n")):
            continue
        excluded = spans if fn is module else [
            (o.line, o.end) for o in funcs if o is not fn and fn.line < o.line and o.end <= fn.end]
        scan = _Scan(fn, f.lang, excluded)
        try:
            leaves = scan.python() if f.lang == "python" else scan.brace(0, len(scan.raw), Ctx())
        except RecursionError:
            continue
        if leaves:
            yield fn, leaves


def rewrite(f: FileFacts) -> None:
    """Find the hand-rolled dispatch of ``f`` and record it on ``f``: a synthetic branch
    function per route-bearing branch (added to ``f.funcs``, with the calls inside its lines moved
    onto it) and the routes in ``f.dispatch``."""
    added: list[Func] = []
    taken: set[str] = {fn.qname for fn in f.funcs}
    for fn, leaves in list(_branch_funcs(f)):
        key = _fn_key(f, fn)
        base = fn.name if not fn.anon else f"anon@{fn.line}"
        owned: list[tuple[Leaf, Func]] = []
        for leaf in leaves:
            fallback = method_of_name(fn.name)
            methods = leaf.methods or ((fallback,) if fallback else ("ANY",))
            pairs = [(m, p) for m in methods for p in leaf.paths][:MAX_ROUTES_PER_LEAF]
            if not pairs:
                continue
            name = f"{base}[{pairs[0][0]} {pairs[0][1]}]"
            while (f"{fn.cls}.{name}" if fn.cls else name) in taken:
                name = f"{name[:-1]}#{leaf.line}]"
            taken.add(f"{fn.cls}.{name}" if fn.cls else name)
            first = max(leaf.first, fn.body_line)
            bfn = Func(name, leaf.line, leaf.end, fn.cls, [], [], "",
                       _slice(fn, first, leaf.end), first)
            owned.append((leaf, bfn))
            f.dispatch += [DispatchRoute(m, p, leaf.line, bfn.qname, None,
                                         f"hand-rolled dispatch: {leaf.evidence}", key, fn.cls)
                           for m, p in pairs]
        if not owned:
            continue
        # the regex fallback can mistake a call statement inside a body for a method declaration
        # (a body-less "function" inside the dispatcher): its calls belong to the dispatcher
        stray = {(o.qname, o.line) for o in f.funcs
                 if o is not fn and fn.line < o.line and o.end <= fn.end and not o.body.strip()}
        stray_names = {q for q, _ in stray}
        moved: list[Call] = []
        for c in f.calls:
            if c.fn == key or (c.fn in stray_names and fn.line < c.line <= fn.end):
                holders = [b for lf, b in owned if lf.first <= c.line <= lf.end]
                if holders:
                    c = replace(c, fn=min(holders, key=lambda b: b.end - b.line).qname)
            moved.append(c)
        f.calls = moved
        added += [b for _lf, b in owned]
    f.funcs.extend(added)
    f.dispatch += table_routes(f)


# --------------------------------------------------------------------------- #
# Dispatch tables: ``{"/x": handler, ...}``
# --------------------------------------------------------------------------- #


def table_routes(f: FileFacts) -> list[DispatchRoute]:
    """Routes from a literal that maps URL paths to handler names (a dict, an object literal).
    Two or more entries close together, or one under a route-like variable name, count; the
    handler is the name on the right (linked by name later)."""
    text = f.text
    if not text or len(text) > MAX_TABLE_TEXT or not re.search(
            r"""['"`]/[^'"`\s]*['"`]\s*(?::|=>)""", text):
        return []
    starts = _line_starts(text)
    found: list[tuple[re.Match[str], str, str, str]] = []
    for m in _TABLE_ENTRY.finditer(text):
        handler = m.group("h")
        if handler.lower() in _NOT_TABLE_VALUE or handler.isdigit():
            continue
        method = (m.group("m") or m.group("m2") or "").upper()
        tpl = _path_template(m.group("p") or m.group("p2") or "", "equals")
        if tpl and (not method or method in VERBS):
            found.append((m, method or "ANY", tpl, handler))
    groups: list[list[tuple[re.Match[str], str, str, str]]] = []
    for e in found:
        if groups and e[0].start() - groups[-1][-1][0].end() <= 400 and not re.search(
                r";|\bdef\b|\bfunction\b|\bclass\b",
                text[groups[-1][-1][0].end():e[0].start()]):
            groups[-1].append(e)
        else:
            groups.append([e])
    out: list[DispatchRoute] = []
    for grp in groups:
        head = text[max(0, grp[0][0].start() - 80):grp[0][0].start()].split("\n")[-1]
        if len(grp) < 2 and not _ROUTEISH_VAR.search(head):
            continue
        for m, method, tpl, handler in grp:
            parts = re.split(r"\.|::|->", handler)
            qual = ".".join(parts[:-1])
            qual = "" if qual in ("self", "this", "$this") else qual
            out.append(DispatchRoute(method, tpl, _line_of(starts, m.start()), None,
                                     (parts[-1], qual),
                                     f"dispatch table entry {_compact(m.group(0))}"))
    return out


__all__ = ["Cond", "analyse", "method_of_name", "rewrite", "table_routes"]
