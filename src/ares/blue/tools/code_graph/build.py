"""Build, link and refresh the semantic application graph (design §5.2 "Build rules").

Inputs (the no-leak boundary): the files under the run workspace that the frozen ``search``
tool would search (the same skipped directories, no symlinks, the same size cap), read through
the tool layer (:meth:`ToolContext.resolve`), and nothing else. The builder takes only the
workspace handle (a :class:`~ares.blue.tools.base.ToolContext`); it reads ``ctx.workspace`` and
``ctx.resolve`` and no other attribute of it, and imports none of the case, oracle, retest or
route-map modules. The graph is a pure function of the file contents. Parsing is reading: no
source is executed, imported or evaluated; a parser exception on a file degrades that file to
the lexical extractor, never aborts the run.

Not a tool call: it charges no tool call; the arm charges its wall time to the run meter and
records it as ``other_s``. Caps: 20 s wall, 5,000 files, 2 MB per file, 50,000 nodes, 200,000
edges. Past a cap the graph is ``partial`` (every query result then says so); an internal error
leaves status ``unavailable:<reason>`` and the arm offers no ``graph_query``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from ares.blue.loop import ToolError
from ares.blue.tools.base import ToolContext
from ares.blue.tools.code_graph import extract_lexical, extract_python, ts_support
from ares.blue.tools.code_graph.conventions import FilePart, build_part
from ares.blue.tools.code_graph.model import (
    CallSite,
    Edge,
    GlobalGuard,
    Graph,
    LangStat,
    Node,
    Ref,
)
from ares.blue.tools.fs import MAX_SEARCH_FILE_BYTES, _walk_files

LANG_OF_EXT: dict[str, str] = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript", ".cs": "csharp",
    ".java": "java", ".php": "php"}
NOT_INDEXED_EXT: dict[str, str] = {
    ".go": "go", ".rb": "ruby", ".rs": "rust", ".kt": "kotlin", ".kts": "kotlin",
    ".scala": "scala", ".swift": "swift", ".c": "c", ".h": "c", ".cc": "c++", ".cpp": "c++",
    ".cxx": "c++", ".hpp": "c++", ".dart": "dart", ".ex": "elixir", ".exs": "elixir",
    ".pl": "perl", ".lua": "lua", ".vb": "vb", ".fs": "f#", ".groovy": "groovy",
    ".clj": "clojure", ".erl": "erlang", ".hs": "haskell", ".sh": "shell", ".ps1": "powershell"}
_CONFIG_NAME = re.compile(
    r"^(appsettings(\.[\w-]+)?\.json|\.env(\.example|\.sample|\.template|\.dist)?|"
    r"application(-[\w]+)?\.(properties|ya?ml)|web\.config)$")
MAX_CONFIG_KEYS = 200


@dataclass(frozen=True)
class Limits:
    wall_s: float = 20.0
    max_files: int = 5_000
    max_file_bytes: int = MAX_SEARCH_FILE_BYTES
    max_nodes: int = 50_000
    max_edges: int = 200_000


# --------------------------------------------------------------------------- #
# One file
# --------------------------------------------------------------------------- #


def config_keys(name: str, text: str) -> list[tuple[str, int]]:
    """Key NAMES and their lines from a config file; values are never read into the graph."""
    keys: list[tuple[str, int]] = []
    lines = text.splitlines()
    if name.endswith(".json"):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            data = None

        def flat(obj: object, prefix: str, depth: int) -> list[str]:
            out: list[str] = []
            if isinstance(obj, dict) and depth < 4:
                for k, v in obj.items():
                    key = f"{prefix}.{k}" if prefix else str(k)
                    out.append(key)
                    out.extend(flat(v, key, depth + 1))
            return out

        for key in flat(data, "", 0):
            leaf = key.rsplit(".", 1)[-1]
            line = next((i for i, ln in enumerate(lines, 1) if f'"{leaf}"' in ln), 1)
            keys.append((key, line))
    elif name.endswith((".yml", ".yaml")):
        for i, ln in enumerate(lines, 1):
            m = re.match(r"^\s*([\w.\-]+)\s*:", ln)
            if m and not ln.lstrip().startswith("#"):
                keys.append((m.group(1), i))
    elif name.endswith(".properties"):
        for i, ln in enumerate(lines, 1):
            m = re.match(r"^\s*([\w.\-\[\]]+)\s*[=:]", ln)
            if m and not ln.lstrip().startswith(("#", "!")):
                keys.append((m.group(1), i))
    else:  # .env style
        for i, ln in enumerate(lines, 1):
            m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", ln)
            if m:
                keys.append((m.group(1), i))
    return keys[:MAX_CONFIG_KEYS]


# The lexical extractor is super-linear in the size and nesting of a file (measured, QA
# 2026-11-29: a 546 KB UMD library took 66 s, an 89 KB minified jQuery 14 s and a 283 KB one
# more than 100 s, against 0.1 to 0.6 s for tree-sitter), and the 20 s wall cap of a build is only
# checked between files. So it does not read a file past these bounds: the file is listed as
# unparsed (the header's "n/m files"), which is what the spec asks for a file that times out.
# The bounds are on the content, so the graph stays a pure function of the files.
LEXICAL_MAX_CHARS = 120_000
LEXICAL_MAX_LINE = 1_000  # minified or generated code is one very long line


def _too_costly_for_lexical(text: str) -> bool:
    return len(text) > LEXICAL_MAX_CHARS or max(map(len, text.split("\n")), default=0) \
        > LEXICAL_MAX_LINE


def extract_file(rel: str, text: str, lang: str, mode: str, dispatch: bool = False) -> FilePart:
    """The part of one file: tree-sitter or ``ast`` when it parses, the lexical extractor
    otherwise; a file neither can read (or the lexical extractor would take too long on) is an
    empty, unparsed part. ``dispatch``: also read routes off branches on the request path or
    method (Blue v2.1)."""
    if lang == "python":
        with contextlib.suppress(Exception):  # SyntaxError, RecursionError...: degrade
            return build_part(extract_python.collect(text, rel), lexical=False, extractor="ast",
                              dispatch=dispatch)
    elif mode == "auto" and ts_support.available("tsx" if rel.endswith(".tsx") else lang):
        with contextlib.suppress(Exception):  # a parser failure on this file: lexical instead
            from ares.blue.tools.code_graph import ts_collect

            return build_part(ts_collect.collect(lang, text, rel), lexical=False,
                              extractor="tree-sitter", dispatch=dispatch)
    if _too_costly_for_lexical(text):
        return FilePart(rel, lang, "regex", parsed=False)
    try:
        lexical_facts = extract_lexical.collect(lang, text, rel)
        part = build_part(lexical_facts, lexical=True, extractor="regex", dispatch=dispatch)
        if lang == "python":
            part.parsed = False
        return part
    except Exception:  # noqa: BLE001
        return FilePart(rel, lang, "regex", parsed=False)


# --------------------------------------------------------------------------- #
# The graph of a workspace
# --------------------------------------------------------------------------- #


def _file_sig(path: object) -> tuple[int, int]:
    st = path.stat()  # type: ignore[attr-defined]
    return st.st_size, st.st_mtime_ns


class CodeGraph:
    """The graph of one workspace: built once at run start, refreshed before each query.

    ``extractor``: ``auto`` (tree-sitter where installed, else the lexical extractor) or
    ``regex`` (always lexical for non-Python languages). ``dispatch`` (Blue v2.1, off by default):
    also read routes off hand-rolled dispatch, a branch on the request path or method in code
    (:mod:`ares.blue.tools.code_graph.dispatch`).
    """

    def __init__(self, ctx: ToolContext, *, extractor: str = "auto",
                 limits: Limits = Limits(), clock: Callable[[], float] = time.monotonic,  # noqa: B008
                 dispatch: bool = False) -> None:
        if extractor not in ("auto", "regex"):
            raise ValueError(f"unknown graph extractor {extractor!r}")
        self._ctx = ctx
        self._mode = extractor
        self._dispatch = dispatch  # v2.1: routes from branches on the request path or method
        self._limits = limits
        self._clock = clock
        self._parts: dict[str, FilePart] = {}
        self._sigs: dict[str, tuple[int, int]] = {}
        self._not_indexed: dict[str, int] = {}
        self._skipped_big = 0
        self._truncated = False
        self.build_s = 0.0
        self.graph = Graph(status="unavailable:not built")

    # -- build ---------------------------------------------------------------------

    def build(self) -> Graph:
        start = self._clock()
        try:
            self._scan(full=True)
            self.graph = self._link()
        except Exception as exc:  # noqa: BLE001 - an internal error disables the graph tools
            self.graph = Graph(status=f"unavailable:{type(exc).__name__}")
        self.build_s = self._clock() - start
        return self.graph

    def refresh(self) -> Graph:
        """Re-extract the files whose content changed since the last build (the model's
        own edits) and relink; a no-op when nothing changed."""
        if self.graph.status.startswith("unavailable"):
            return self.graph
        try:
            if self._scan(full=False):
                self.graph = self._link()
        except Exception as exc:  # noqa: BLE001
            self.graph = Graph(status=f"unavailable:{type(exc).__name__}")
        return self.graph

    def _scan(self, *, full: bool) -> bool:
        """Walk the workspace; (re)extract new or changed files; drop deleted ones."""
        ctx, lim = self._ctx, self._limits
        deadline = self._clock() + lim.wall_s
        seen: set[str] = set()
        changed = False
        total_nodes = sum(len(p.nodes) for p in self._parts.values())
        n_files = 0
        not_indexed: dict[str, int] = {}
        for path in _walk_files(ctx.workspace, ctx.workspace):
            rel = path.relative_to(ctx.workspace).as_posix()
            name = PurePosixPath(rel).name
            ext = PurePosixPath(rel).suffix.lower()
            lang = LANG_OF_EXT.get(ext)
            is_config = bool(_CONFIG_NAME.match(name))
            if lang is None and not is_config:
                if ext in NOT_INDEXED_EXT:
                    label = NOT_INDEXED_EXT[ext]
                    not_indexed[label] = not_indexed.get(label, 0) + 1
                continue
            n_files += 1
            if n_files > lim.max_files or self._clock() > deadline \
                    or total_nodes > lim.max_nodes:
                self._truncated = True
                break
            try:
                sig = _file_sig(path)
            except OSError:
                continue
            if sig[0] > lim.max_file_bytes:
                self._skipped_big += 1
                continue
            seen.add(rel)
            if self._sigs.get(rel) == sig and rel in self._parts:
                continue
            target, _rel = ctx.resolve(rel)  # the tool layer: confinement before any read
            try:
                data = target.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8192]:
                continue
            digest = hashlib.sha256(data).hexdigest()
            self._sigs[rel] = sig
            old = self._parts.get(rel)
            if old is not None and old.content_hash == digest:
                continue
            text = data.decode("utf-8", errors="replace")
            if is_config and lang is None:
                from ares.blue.tools.code_graph.facts import FileFacts

                facts = FileFacts(rel, "config", config_keys=config_keys(name, text), text="")
                part = build_part(facts, lexical=False, extractor="config")
            elif lang is not None:
                part = extract_file(rel, text, lang, self._mode, self._dispatch)
            else:
                continue
            part.content_hash = digest
            self._parts[rel] = part
            total_nodes += len(part.nodes)
            changed = True
        gone = [r for r in self._parts if r not in seen and not self._truncated]
        for r in gone:
            del self._parts[r]
            self._sigs.pop(r, None)
            changed = True
        if not_indexed != self._not_indexed:
            self._not_indexed = not_indexed
            changed = True
        return changed or full

    # -- link ----------------------------------------------------------------------

    def _link(self) -> Graph:
        g = link(self._parts)
        g.not_indexed = dict(sorted(self._not_indexed.items()))
        stats: dict[str, LangStat] = {}
        for part in self._parts.values():
            if part.lang == "config":
                continue
            st = stats.setdefault(part.lang, LangStat())
            st.seen += 1
            if part.parsed:
                st.parsed += 1
            if part.extractor == "regex":
                st.regex += 1
        for st_lang, st in stats.items():
            used = {p.extractor for p in self._parts.values() if p.lang == st_lang}
            st.extractor = "+".join(sorted(used, key=lambda e: ["ast", "tree-sitter",
                                                                "regex"].index(e)
                                           if e in ("ast", "tree-sitter", "regex") else 9))
        g.langs = dict(sorted(stats.items()))
        too_big = len(g.nodes) > self._limits.max_nodes or len(g.edges) > self._limits.max_edges
        if len(g.edges) > self._limits.max_edges:
            g.edges = tuple(sorted(g.edges)[:self._limits.max_edges])
            g.index()
        g.status = "partial" if (self._truncated or too_big) else "ok"
        return g

    # -- reporting -----------------------------------------------------------------

    def summary(self) -> dict[str, object]:
        """The graph block of the v2 diagnostics note."""
        g = self.graph
        nodes, edges = g.counts()
        extra: dict[str, object] = {}
        if self._dispatch:  # v2.1 only, so a round-3 note is unchanged
            extra["dispatch_routes"] = sum(1 for n in g.nodes.values()
                                           if n.kind == "route" and n.framework == "dispatch")
        return {**extra,
            "status": g.status, "graph_digest": g.digest() if g.nodes or g.edges else "",
            "build_s": round(self.build_s, 3),
            "files_seen": sum(s.seen for s in g.langs.values()),
            "files_parsed": sum(s.parsed for s in g.langs.values()),
            "extractors": {k: v.extractor for k, v in g.langs.items()},
            "not_indexed": dict(g.not_indexed), "nodes": nodes, "edges": edges}

    def header(self) -> str:
        """The per-language line every graph result starts with."""
        g = self.graph
        bits = [f"{lang}: {st.extractor} ({st.parsed}/{st.seen} files)"
                for lang, st in g.langs.items()]
        text = "index: " + ("; ".join(bits) if bits else "no indexed source files")
        if g.not_indexed:
            text += "; not indexed: " + ", ".join(f"{k} ({v})" for k, v in g.not_indexed.items())
        if g.partial:
            text += "; index: partial"
        return text


# --------------------------------------------------------------------------- #
# Linking (cross-file resolution by name)
# --------------------------------------------------------------------------- #

_STEM_PREFIX = re.compile(r"^(Create|Update|New|Patch|Edit|Upsert|Delete|Add|Put|Post|Get)")
_STEM_SUFFIX = re.compile(r"(Dto|DTO|Request|Response|Command|Query|ViewModel|Input|Payload|"
                          r"Body|Model|Schema|Form|Create|Update|Base|In|Out|Read|Write)$")
MAX_CALL_TARGETS = 3


def _simple(name: str) -> str:
    return name.strip().lstrip("_@$").removeprefix("this.").removeprefix("self.").lstrip("_")


def _entity_keys(name: str) -> set[str]:
    low = name.lower()
    return {low, low + "s", low + "es", low.removesuffix("s"), low.removesuffix("es")}


def _stem(name: str) -> str:
    cur = name
    for _ in range(3):
        nxt = _STEM_SUFFIX.sub("", _STEM_PREFIX.sub("", cur))
        if nxt == cur or not nxt:
            break
        cur = nxt
    return cur


def link(parts: dict[str, FilePart]) -> Graph:
    """Merge the file parts and resolve their references into one graph."""
    nodes: dict[str, Node] = {}
    edges: set[Edge] = set()
    callsites: dict[str, list[CallSite]] = {}
    global_guards: list[GlobalGuard] = []
    unresolved: list[str] = []
    refs: list[Ref] = []
    class_ids: set[str] = set()
    field_types: dict[tuple[str, str], dict[str, str]] = {}
    param_types: dict[str, dict[str, str]] = {}
    aliases: list[tuple[str, str]] = []
    bodies: dict[str, object] = {}
    for path in sorted(parts):
        p = parts[path]
        for n in p.nodes:
            nodes.setdefault(n.id, n)
        edges.update(p.edges)
        for cs in p.callsites:
            callsites.setdefault(cs.fn, []).append(cs)
        global_guards.extend(p.global_guards)
        unresolved.extend(p.unresolved_security)
        refs.extend(p.refs)
        class_ids |= p.class_ids
        for cname, ft in p.field_types.items():
            field_types[(path, cname)] = ft
        aliases.extend(p.aliases)
        bodies.update(p.bodies)
        param_types.update(p.param_types)

    def conf_of(ref_conf: str, lexical_part: bool) -> str:
        return "lexical" if lexical_part else ref_conf

    lexical_paths = {path for path, p in parts.items() if p.extractor == "regex"}

    # -- indexes ---------------------------------------------------------------------
    by_name: dict[str, list[Node]] = {}
    for n in nodes.values():
        if n.kind in ("route", "config") or ":guard:" in n.id or "#ownership@" in n.id:
            continue
        by_name.setdefault(n.name, []).append(n)
    entities = [n for n in nodes.values() if n.kind == "entity" and n.id in class_ids]
    for n in nodes.values():  # entities declared without a class (Mongoose model('Doc'))
        if n.kind == "entity" and n not in entities:
            entities.append(n)
    ent_by_key: dict[str, list[Node]] = {}  # lenient (case and plural): SQL tables, mappers
    ent_exact: dict[str, list[Node]] = {}  # exact identifiers: entity names and aliases
    for e in entities:
        ent_exact.setdefault(e.name, []).append(e)
        for k in _entity_keys(e.name):
            ent_by_key.setdefault(k, []).append(e)
    for ent_name, alias in aliases:
        for e in [x for x in entities if x.name == ent_name][:1]:
            if e not in ent_exact.setdefault(alias, []):
                ent_exact[alias].append(e)
            for k in _entity_keys(alias):
                if e not in ent_by_key.setdefault(k, []):
                    ent_by_key[k].append(e)
    dto_by_name = {n.name: n for n in nodes.values() if n.kind == "dto" and n.id in class_ids}
    implementers: dict[str, set[str]] = {}
    for n in nodes.values():
        for b in n.bases.split(",") if n.bases else ():
            implementers.setdefault(b, set()).add(n.name)

    def add_edge(kind: str, src: str, dst: str, evidence: str, conf: str, op: str = "") -> None:
        if src != dst and src in nodes and dst in nodes:
            edges.add(Edge(kind, src, dst, evidence, conf, op))

    # -- references ------------------------------------------------------------------
    for ref in refs:
        lex = ref.path in lexical_paths
        ev = f"{ref.path}:{ref.line}"
        src = nodes.get(ref.src)
        if ref.kind == "call":
            _link_call(ref, src, by_name, field_types, param_types, implementers, nodes, edges,
                       ev, lex, class_ids, ent_exact)
        elif ref.kind == "routes_to":
            cands = [n for n in by_name.get(ref.name, ()) if n.kind != "route"]
            if ref.qual:
                q = _simple(re.split(r"::|->|\\.", ref.qual)[-1]).lower()
                narrowed = [n for n in cands if n.cls and n.cls.lower() == q] or [
                    n for n in cands if n.cls and (q in n.cls.lower() or n.cls.lower() in q)]
                if not narrowed:  # `views.note_detail`: the qualifier is a module, not a class
                    narrowed = [n for n in cands if not n.cls and re.sub(
                        r"\.\w+$", "", n.path.rsplit("/", 1)[-1]).lower() == q]
                cands = narrowed or ([] if q and any(n.cls for n in cands) else cands)
            for tgt in sorted(cands, key=lambda n: (n.path != ref.path, n.id))[:1]:
                add_edge("routes_to", ref.src, tgt.id, ev, conf_of("inferred", lex))
                if tgt.kind in ("symbol", "service", "repository"):
                    nodes[tgt.id] = replace(tgt, kind="handler",
                                            evidence=f"bound to {src.name if src else 'a route'}",
                                            confidence=conf_of("inferred", lex))
        elif ref.kind == "uses_dto":
            used = dto_by_name.get(ref.name)
            if used is not None and src is not None and src.id != used.id:
                add_edge("uses_dto", ref.src, used.id, ev, conf_of("syntactic", lex))
        elif ref.kind == "maps_to":
            dto = dto_by_name.get(ref.src_name)
            for ent in ent_by_key.get(ref.name.lower(), ())[:1]:
                if dto is not None:
                    add_edge("maps_to", dto.id, ent.id, ev, conf_of("syntactic", lex))
        elif ref.kind == "touch":
            for ent in ent_by_key.get(ref.name.lower(), ())[:2]:
                add_edge("touches", ref.src, ent.id, ev, conf_of(ref.confidence, lex),
                         ref.op or "unknown")

    # same-stem dto -> entity (inferred)
    ent_by_low = {e.name.lower(): e for e in entities}
    for dto in dto_by_name.values():
        same = ent_by_low.get(_stem(dto.name).lower())
        if same is not None and same.id != dto.id:
            add_edge("maps_to", dto.id, same.id, f"{dto.path}:{dto.line}",
                     conf_of("inferred", dto.path in lexical_paths))

    # ORM access: a function that names an entity next to database access touches it
    for fid in sorted(bodies):
        node = nodes.get(fid)
        body = bodies[fid]
        if node is None or not getattr(body, "anchor", False) or node.kind in (
                "entity", "dto", "guard", "route", "config") or fid in class_ids:
            continue
        hit: dict[str, Node] = {}
        for ident in getattr(body, "idents", ()):
            for e in ent_exact.get(ident, ()):
                hit[e.id] = e
        if not hit:
            continue
        op = "write" if getattr(body, "write", False) else "read"
        lex = node.path in lexical_paths
        ev = f"{node.path}:{node.line}"
        carrier = node.id
        if node.kind != "repository":
            carrier = f"{node.id}@db"
            nodes.setdefault(carrier, Node(
                id=carrier, kind="repository", name=f"{node.name}@db", path=node.path,
                line=node.line, end=node.end, lang=node.lang, cls=node.cls,
                confidence=conf_of("inferred", lex),
                evidence="database access in the function body"))
            edges.add(Edge("calls", node.id, carrier, ev, conf_of("inferred", lex)))
        for e in sorted(hit.values()):
            edges.add(Edge("touches", carrier, e.id, ev, conf_of("inferred", lex), op))

    # guard placeholders resolved to their definition (a middleware function, a guard class)
    _promote_guards(nodes, edges, global_guards, by_name, class_ids)

    g = Graph(nodes=nodes, edges=tuple(sorted(_dedupe(edges))),
              callsites={k: tuple(v) for k, v in sorted(callsites.items())},
              global_guards=tuple(sorted(set(global_guards), key=lambda x: (x.path, x.line,
                                                                            x.guard))),
              unresolved_security=tuple(sorted(set(unresolved))),
              class_ids=frozenset(i for i in class_ids if i in nodes))
    g.index()
    return g


def _norm(name: str, *, interface: bool = False) -> str:
    low = name.lower().replace("_", "").replace("$", "").replace("@", "")
    if interface and low.startswith("i") and len(low) > 3:
        low = low[1:]
    for long, short in (("repository", "repo"), ("service", "svc"), ("controller", "ctrl"),
                        ("manager", "mgr")):
        low = low.replace(long, short)
    return low


def _link_call(ref: Ref, src: Node | None, by_name: dict[str, list[Node]],
               field_types: dict[tuple[str, str], dict[str, str]],
               param_types: dict[str, dict[str, str]], implementers: dict[str, set[str]],
               nodes: dict[str, Node], edges: set[Edge], ev: str, lex: bool,
               class_ids: set[str], ent_exact: dict[str, list[Node]]) -> None:
    """A call to ``ref.name`` becomes a ``calls`` edge when the callee can be told: an
    unqualified or ``this`` call in the same class or file (``syntactic``); a call through a
    field or parameter whose declared type, or one of its implementers, owns a method of that
    name (``syntactic``); a static call on a class name (``syntactic``); a call whose receiver's
    name matches a class's (``inferred``). A receiver that names an entity or a ``DbSet`` is
    data access, left to ``touches``. Nothing is guessed from the method name alone when a
    receiver is given."""
    cands = [n for n in by_name.get(ref.name, ()) if n.id != ref.src]
    if src is None:
        return
    qual_last = re.split(r"::|->|\.", ref.qual)[-1] if ref.qual else ""
    q = _simple(qual_last)
    plain = ref.qual in ("", "self", "this", "cls", "base", "$this", "parent", "static")
    chosen: list[tuple[Node, str]] = []
    if plain:
        pool = [n for n in cands if n.id not in class_ids or ref.name[:1].isupper()]
        same_cls = [n for n in pool if n.path == ref.path and n.cls == ref.cls and n.cls]
        same_file = [n for n in pool if n.path == ref.path]
        if same_cls:
            chosen = [(same_cls[0], "syntactic")]
        elif same_file:
            chosen = [(same_file[0], "syntactic")]
        else:
            chosen = [(n, "inferred") for n in sorted(pool, key=lambda n: n.id)
                      ][:MAX_CALL_TARGETS]
    elif q:
        if q in ent_exact or q.rstrip("s") in ent_exact:
            return  # `_db.Docs.Update(...)`, `Doc.query...`: data access, see `touches`
        type_text = (field_types.get((ref.path, ref.cls), {}).get(q, "")
                     or param_types.get(ref.src, {}).get(q, ""))
        tokens = set(re.findall(r"[A-Za-z_]\w*", type_text))
        classes = set(tokens)
        for tok in tokens:
            classes |= implementers.get(tok, set())
        typed = [n for n in cands if n.cls and n.cls in classes]
        exact = [n for n in cands if n.cls and n.cls.lower() == q.lower()]
        named = [n for n in cands if n.cls and len(_norm(q)) >= 3 and (
            _norm(n.cls, interface=True) == _norm(q)
            or _norm(n.cls, interface=True).endswith(_norm(q)))]
        if typed:
            chosen = [(n, "syntactic") for n in sorted(typed, key=lambda n: n.id)
                      ][:MAX_CALL_TARGETS]
        elif exact:
            chosen = [(n, "syntactic") for n in sorted(exact, key=lambda n: n.id)
                      ][:MAX_CALL_TARGETS]
        elif named:
            chosen = [(n, "inferred") for n in sorted(named, key=lambda n: n.id)
                      ][:MAX_CALL_TARGETS]
        elif classes:
            # a method the project does not define (a Spring Data or EF member): the call
            # reaches the declared type itself
            for cname in sorted(classes):
                for cn in by_name.get(cname, ()):
                    if cn.id in class_ids and cn.kind in ("service", "repository"):
                        chosen.append((cn, "inferred"))
    for tgt, conf in chosen:
        if tgt.kind in ("route", "config", "entity", "dto") and tgt.id in class_ids:
            continue
        edges.add(Edge("calls", ref.src, tgt.id, ev, "lexical" if lex else conf))


_RANK = {"syntactic": 0, "inferred": 1, "lexical": 2}


def _dedupe(edges: set[Edge]) -> list[Edge]:
    """One edge per (kind, src, dst, op): the most certain, then the earliest evidence."""
    best: dict[tuple[str, str, str, str], Edge] = {}
    for e in sorted(edges):
        key = (e.kind, e.src, e.dst, e.op)
        cur = best.get(key)
        if cur is None or (_RANK[e.confidence], e.evidence) < (_RANK[cur.confidence],
                                                               cur.evidence):
            best[key] = e
    return list(best.values())


def _promote_guards(nodes: dict[str, Node], edges: set[Edge], gguards: list[GlobalGuard],
                    by_name: dict[str, list[Node]], class_ids: set[str]) -> None:
    """A guard placeholder whose name is a function or class in the project becomes that
    definition (kind ``guard``), so a changed line inside it is a changed guard."""
    remap: dict[str, str] = {}
    for gid, g in sorted(nodes.items()):
        if g.kind != "guard" or ":guard:" not in g.id:
            continue  # a synthesized ownership check has no definition to promote
        base = g.name.split("(")[0].strip()
        defs = [n for n in by_name.get(base, ()) if n.kind in ("symbol", "handler", "service")
                and ":guard:" not in n.id and n.kind != "route"]
        if not defs:
            continue
        d = sorted(defs, key=lambda n: (n.path != g.path, n.id))[0]
        nodes[d.id] = replace(d, kind="guard", guard_kind=g.guard_kind,
                              confidence=g.confidence,
                              evidence=f"guard definition ({g.guard_kind})")
        remap[gid] = d.id
    if not remap:
        return
    for gid in remap:
        del nodes[gid]
    for e in list(edges):
        if e.dst in remap or e.src in remap:
            edges.discard(e)
            edges.add(replace(e, dst=remap.get(e.dst, e.dst), src=remap.get(e.src, e.src)))
    gguards[:] = [replace(g, guard=remap.get(g.guard, g.guard)) for g in gguards]


__all__ = ["CodeGraph", "Limits", "ToolError", "config_keys", "extract_file", "link"]
