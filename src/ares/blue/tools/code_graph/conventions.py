"""Facts to graph: the framework conventions (design §5.2), one engine for every language.

:func:`build_part` turns one file's :class:`~ares.blue.tools.code_graph.facts.FileFacts` into a
:class:`FilePart`: nodes, edges whose both ends are in the file, and :class:`Ref` references
the linker resolves across files by name. Whatever parser found the facts, the framework
knowledge is here, once. ``lexical=True`` (facts from the regex fallback) makes every node and
edge ``lexical``.

Covered conventions: Flask and FastAPI routes with ``Depends`` guards, Django ``urls.py``,
SQLAlchemy and pydantic models, ``execute(`` sites; Express and Fastify chains, NestJS
``@UseGuards``, TypeORM/Sequelize/Mongoose; ASP.NET controllers and minimal APIs, EF Core;
Spring MVC and JPA, ``SecurityFilterChain`` as a config node; Laravel routes with
``->middleware(...)``, Eloquent models, FormRequests. Absence of a guard edge means the
extractor found none, not that a route is vulnerable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from ares.blue.tools.code_graph import dispatch as dispatch_mod
from ares.blue.tools.code_graph.facts import Attr, Call, Cls, FileFacts, Func
from ares.blue.tools.code_graph.model import CallSite, Edge, GlobalGuard, Node, Ref
from ares.blue.tools.code_graph.roles import (
    Role,
    access_check_kind,
    classify_class,
    guard_attr,
    guard_kind_for,
    looks_like_guard,
    split_args,
)

VERBS = ("get", "post", "put", "patch", "delete", "head", "options")
MAX_REFS_PER_FILE = 20_000
_ANON_ID = re.compile(r":anon@\d+$")
MAX_IDENTS = 400

STRING = re.compile(r"""(?:[rRbBuUfF]{0,2})(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`([^`]*)`)""")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
TYPE_TOKEN = re.compile(r"[A-Z][A-Za-z0-9_]*")
SQL_VERB = re.compile(r"\b(select|insert\s+into|update|delete\s+from|merge\s+into|"
                      r"replace\s+into|create\s+table|drop\s+table|truncate)\b", re.IGNORECASE)
SQL_TABLE = re.compile(r"\b(?:from|join|into|update|table)\s+[`\"\[]?([A-Za-z_]\w*)",
                       re.IGNORECASE)
EXEC_STRONG = {"execute", "executemany", "executescript", "executeQuery", "executeUpdate",
               "createNativeQuery", "ExecuteSqlRaw", "ExecuteSqlInterpolated", "FromSqlRaw",
               "FromSqlInterpolated", "SqlQuery", "ExecuteSql", "exec", "nativeQuery",
               "prepareStatement", "createStatement", "raw", "whereRaw", "selectRaw",
               "QueryAsync", "ExecuteAsync", "QueryFirstOrDefault", "QuerySingle", "ExecuteScalar",
               "ExecuteReader", "ExecuteNonQuery", "createQuery"}
EXEC_WEAK = {"query", "Query", "Execute"}  # need an SQL string or a db-ish receiver
DBISH = re.compile(r"(db|pool|client|conn|connection|knex|sequelize|manager|repo|repository|"
                   r"entityManager|em|cursor|session|database|dbContext|_context|ctx)$",
                   re.IGNORECASE)
DB_ANCHOR = re.compile(
    r"\b(session|db|dbContext|_context|context|repository|repo|objects|manager|em|"
    r"entityManager|collection|connection|conn|cursor|DbSet|Set<)\b|"
    r"(?:\.|::|->)(query|objects|find|findOne|findAll|findBy\w*|filter|filter_by|where|Where|"
    r"select|save|SaveChanges\w*|FirstOrDefault\w*|SingleOrDefault\w*|ToList\w*|Include|"
    r"Find\w*|Add|Remove|Update|insert|update|delete|remove|get_or_404|first_or_404|create|"
    r"destroy|all|first)\b")
WRITE_VERB = re.compile(r"\b(add|save|SaveChanges\w*|update|Update|delete|Delete|remove|Remove|"
                        r"insert|Insert|create|Create|merge|commit|persist|upsert|bulk_\w+|"
                        r"destroy|store|flush|AddAsync|UpdateRange|RemoveRange|findByIdAndUpdate|"
                        r"findOneAndUpdate|updateOne|deleteOne|insertOne)\b")
PRINCIPAL = (r"(?:current_user|request\.user|req\.user|User\.Identity|User\.FindFirst\w*|"
             r"ClaimsPrincipal|Principal|Auth::id\(\)|auth\(\)->id\(?\)?|\$request->user\(\)|"
             r"\bcurrentUser\b|get_current_user|\buser_id\b|\buserId\b|getUserId|"
             r"authentication\.getPrincipal\(\)|SecurityContextHolder|@AuthenticationPrincipal)")
OWNER = (r"(?:owner(?:_?[iI]d)?|\.user_?[iI]d|\.userId|account_?[iI]d|accountId|tenant_?[iI]d|"
         r"tenantId|created_?[bB]y|author_?[iI]d|\.user\b|\.owner\b|OwnerId|UserId|AccountId|"
         r"->user_id|->owner_id)")
COMPARE = r"(?:==|!=|===|!==|\.equals\(|\.Equals\(|\bis\b|\bnot\b)"
PRINCIPAL_PARAM = re.compile(
    r"Depends\(|Security\(|AuthenticationPrincipal|ClaimsPrincipal|\bPrincipal\b|"
    r"CurrentUser|current_user|\bAuthUser\b|\bRequestUser\b|\bUserDetails\b|\bAuthed\w*")
PRINCIPAL_NAMES = {"current_user", "principal", "currentUser", "me", "auth_user", "authUser",
                   "current_user_id", "currentUserId", "user_id", "userId"}


def _ownership_rx(var_names: frozenset[str]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    extra = "|".join(re.escape(v) for v in sorted(var_names))
    princ = PRINCIPAL if not extra else rf"(?:{PRINCIPAL}|\b(?:{extra})\b)"
    cmp_rx = re.compile(rf"(?=.*{princ})(?=.*{OWNER})(?=.*{COMPARE})")
    flt_rx = re.compile(
        rf"(?=.*{princ})(?=.*(?:filter|where|Where|find|query|WHERE|Where\())(?=.*"
        r"(?:user_?id|owner|account|tenant|created_?by|author))", re.IGNORECASE)
    return cmp_rx, flt_rx
MAPPER = re.compile(
    r"(?:\.Map<(\w+)>\(|\.map\(\s*\w+\s*,\s*(\w+)\.class|\b(\w+)\(\*\*\s*\w+\."
    r"(?:dict|model_dump)\(\)\)|\b(\w+)\.(?:from_dto|fromDto|from_orm|from_request)\(|"
    r"\bnew\s+(\w+)\s*\{\s*\w+\s*=\s*\w+\.\w+)")
PY_MODEL_DEFAULT_GUARD = re.compile(r"Depends\(\s*([\w.]+)|Security\(\s*([\w.]+)")


@dataclass
class FuncBody:
    """What the linker needs to decide a function touches an entity."""

    idents: frozenset[str]
    anchor: bool  # the body shows database access
    write: bool


@dataclass
class FilePart:
    path: str
    lang: str
    extractor: str
    parsed: bool = True
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    refs: list[Ref] = field(default_factory=list)
    callsites: list[CallSite] = field(default_factory=list)
    global_guards: list[GlobalGuard] = field(default_factory=list)
    bodies: dict[str, FuncBody] = field(default_factory=dict)
    aliases: list[tuple[str, str]] = field(default_factory=list)  # (entity name, alias)
    unresolved_security: list[str] = field(default_factory=list)
    class_ids: set[str] = field(default_factory=set)
    param_types: dict[str, dict[str, str]] = field(default_factory=dict)
    field_types: dict[str, dict[str, str]] = field(default_factory=dict)  # class -> field -> type
    content_hash: str = ""


def _methods_of(args: str) -> list[str]:
    """The HTTP methods of ``methods=["GET", "POST"]`` in a decorator or call."""
    m = re.search(r"methods\s*=\s*[\[(]([^\])]*)", args)
    return re.findall(r"""['"](\w+)['"]""", m.group(1)) if m else []


def first_string(text: str) -> str | None:
    m = STRING.search(text)
    if not m:
        return None
    return next((g for g in m.groups() if g is not None), "")


def join_path(prefix: str, path: str) -> str:
    joined = "/" + "/".join(s.strip("/") for s in (prefix, path) if s and s.strip("/"))
    return joined if joined != "/" or not (prefix or path) else "/"


def _type_tokens(text: str) -> list[str]:
    return [t for t in TYPE_TOKEN.findall(text) if t not in _BUILTIN_TYPES]


_BUILTIN_TYPES = {"List", "Dict", "Optional", "Union", "Any", "Set", "Tuple", "Task", "Promise",
                  "ActionResult", "IActionResult", "Response", "Request", "String", "Integer",
                  "Long", "Boolean", "Int", "Void", "Object", "Map", "Collection", "Iterable",
                  "IEnumerable", "ICollection", "Array", "Date", "DateTime", "Guid", "Mono",
                  "Flux", "ResponseEntity", "HttpResponse", "HttpRequest", "Annotated", "Type",
                  "Callable", "Awaitable", "Observable", "Number", "Json", "Self",
                  "Literal", "Sequence", "Mapping", "Iterator", "Generator", "None", "True",
                  "False", "Query", "Header", "Path", "Body", "Form", "File", "Depends",
                  "Security", "Param", "Res", "Req", "NextFunction", "Express", "Router"}


class Builder:
    """One file's conversion; kept as a class so the helpers share the part and the ids."""

    def __init__(self, f: FileFacts, *, lexical: bool, extractor: str) -> None:
        self.f = f
        self.lexical = lexical
        self.part = FilePart(f.path, f.lang, extractor, True)
        self.nodes: dict[str, Node] = {}
        self.edges: set[Edge] = set()
        self.class_node: dict[str, str] = {}
        self.class_role: dict[str, Role] = {}
        self.class_obj: dict[str, Cls] = {}
        self.func_node: dict[str, str] = {}  # qname -> node id
        self.func_obj: dict[str, Func] = {}
        self.anon_by_line: dict[int, Func] = {}
        self.route_ids: list[str] = []
        self.handler_ids: set[str] = set()
        self.group_prefix: dict[str, str] = {}  # MapGroup variable -> its path prefix
        self.guard_nodes: dict[tuple[str, str], str] = {}  # (name, kind) -> placeholder id
        self.refs: list[Ref] = []

    # -- confidence ------------------------------------------------------------------

    def conf(self, c: str) -> str:
        return "lexical" if self.lexical else c

    # -- primitives ------------------------------------------------------------------

    def add_node(self, node: Node) -> Node:
        have = self.nodes.get(node.id)
        if have is not None:
            return have
        self.nodes[node.id] = node
        return node

    def add_edge(self, kind: str, src: str, dst: str, line: int, conf: str, op: str = "") -> None:
        if src == dst:
            return
        self.edges.add(Edge(kind, src, dst, f"{self.f.path}:{line}", self.conf(conf), op))

    def node(self, **kw: object) -> Node:
        kw.setdefault("path", self.f.path)
        kw.setdefault("lang", self.f.lang)
        kw["confidence"] = self.conf(str(kw.get("confidence", "syntactic")))
        return Node(**kw)  # type: ignore[arg-type]

    def guard_placeholder(self, name: str, kind: str, line: int, conf: str) -> str:
        key = (name, kind)
        if key not in self.guard_nodes:
            nid = f"{self.f.path}:guard:{name}"
            if nid in self.nodes and self.nodes[nid].guard_kind != kind:
                nid = f"{nid}#{kind}"
            self.guard_nodes[key] = nid
            self.add_node(self.node(id=nid, kind="guard", name=name, line=line, end=line,
                                    guard_kind=kind, confidence=conf,
                                    evidence=f"guard {name}"))
        return self.guard_nodes[key]

    def attach_guard(self, src: str, name: str, kind: str, line: int, conf: str) -> None:
        """``src`` is guarded by ``name`` (an explicit ``anonymous`` opts out instead)."""
        if kind == "anonymous":
            src_node = self.nodes.get(src)
            if src_node is not None and "anonymous" not in src_node.note:
                self.nodes[src] = Node(**{**src_node.__dict__, "note": "anonymous"})
            return
        gid = self.guard_placeholder(name, kind, line, conf)
        self.add_edge("guarded_by", src, gid, line, conf)

    # -- classes ---------------------------------------------------------------------

    def classes(self) -> None:
        f = self.f
        for c in f.classes:
            role = classify_class(c, f.lang)
            cid = f"{f.path}:{c.name}"
            self.class_role[c.name] = role
            self.class_obj[c.name] = c
            self.class_node[c.name] = cid
            self.part.class_ids.add(cid)
            self.part.field_types[c.name] = {n.lstrip("_@$"): ty for ty, n, _ in c.fields}
            bases = ",".join(sorted({re.split(r"[<\[(]", b.strip(), maxsplit=1)[0].rsplit(
                ".", 1)[-1].strip() for b in c.bases if b.strip()}))
            ev = role.evidence + ("; controller" if role.controller and not role.evidence
                                  else "")
            self.add_node(self.node(id=cid, kind=role.kind, name=c.name, line=c.line, end=c.end,
                                    confidence=role.confidence, evidence=ev, bases=bases))
            table_attrs = [first_string(a.args) for a in c.attrs
                           if a.name.rsplit(".", 1)[-1].removesuffix("Attribute") in ("Table",
                                                                                      "Entity")]
            for alias in [*c.aliases, *[x for x in table_attrs if x]]:
                if role.kind == "entity":
                    self.part.aliases.append((c.name, alias))
            if role.kind == "entity":
                self.part.aliases.append((c.name, c.name))
            self._class_data_edges(c, cid, role)
            self._security_config(c, cid, role)
            for a in c.attrs:  # class-level guards (the controller or a base class)
                for gname, gkind, gconf in guard_attr(a, f.lang):
                    self.attach_guard(cid, gname, gkind, a.line or c.line, gconf)
            for typ, name, _line in c.fields:  # DbSet<T> properties alias entities
                m = re.match(r"(?:DbSet|IDbSet|DbSet\?)<(\w+)>", typ.strip())
                if m:
                    self.part.aliases.append((m.group(1), name))

    def _class_data_edges(self, c: Cls, cid: str, role: Role) -> None:
        """A repository contract over an entity (``JpaRepository<Doc, Long>``) touches it."""
        for b in c.bases:
            m = re.match(r"\s*[\w.]*(?:Repository|DbContext|DbSet)\s*<\s*(\w+)", b)
            if m and role.kind == "repository":
                self.refs.append(Ref("touch", cid, m.group(1), c.line, self.f.path,
                                     confidence="syntactic", op="unknown"))

    def _security_config(self, c: Cls, cid: str, role: Role) -> None:
        attrs = {a.name.rsplit(".", 1)[-1] for a in c.attrs}
        bases = " ".join(c.bases)
        if attrs & {"EnableWebSecurity", "EnableMethodSecurity", "EnableGlobalMethodSecurity"} \
                or "WebSecurityConfigurerAdapter" in bases:
            self._mark_unresolved(cid, c.line, "Spring security configuration")

    def _mark_unresolved(self, anchor_id: str, line: int, what: str) -> None:
        nid = f"{self.f.path}:config:security@{line}"
        self.add_node(self.node(id=nid, kind="config", name="security", line=line, end=line,
                                confidence="inferred", evidence=what,
                                note="unresolved-security"))
        self.part.unresolved_security.append(nid)

    # -- functions -------------------------------------------------------------------

    def functions(self) -> None:
        f = self.f
        for fn in f.funcs:
            if fn.cls and not fn.anon and fn.name in (fn.cls, "constructor", "__construct",
                                                      "__init__"):
                known = self.part.field_types.setdefault(fn.cls, {})
                for prm in fn.params:
                    if prm.name:
                        known.setdefault(prm.name.lstrip("_@$"), prm.type)
                continue
            cls_role = self.class_role.get(fn.cls) if fn.cls else None
            kind = cls_role.kind if cls_role and cls_role.kind in ("service", "repository") \
                else "symbol"
            conf = cls_role.confidence if cls_role and kind != "symbol" else "syntactic"
            if fn.anon:
                nid = f"{f.path}:anon@{fn.line}"
                name = f"<anonymous@{fn.line}>"
                self.anon_by_line[fn.line] = fn
            else:
                nid = f"{f.path}:{fn.qname}"
                name = fn.name
            n = self.add_node(self.node(
                id=nid, kind=kind, name=name, line=fn.line, end=fn.end, cls=fn.cls,
                confidence=conf, evidence=(cls_role.evidence if kind != "symbol" and cls_role
                                           else "")))
            self.func_node.setdefault(fn.qname if not fn.anon else nid, n.id)
            self.func_obj[n.id] = fn
            self.part.param_types[n.id] = {p.name: p.type for p in fn.params if p.name}
            if fn.cls and fn.cls in self.class_node and not fn.anon:
                pass
        self.part.bodies = {}
        for nid, fn in self.func_obj.items():
            self._body(nid, fn)

    def _body(self, nid: str, fn: Func) -> None:
        body = fn.body
        if not body:
            return
        idents = sorted(set(IDENT.findall(body)), key=lambda s: (not s[0].isupper(), s))
        cls = self.class_obj.get(fn.cls)
        extra: set[str] = set()
        if cls is not None:  # `this.docRepo.x()` where docRepo is a field typed Repository<Doc>
            ids = {i.lstrip("_") for i in idents} | set(idents)
            fields = {n.lstrip("_@$"): ty for ty, n, _ in cls.fields}
            fields.update(self.part.field_types.get(fn.cls, {}))
            for name, typ in fields.items():
                if name in ids:
                    extra.update(_type_tokens(typ))
        for p in fn.params:
            extra.update(_type_tokens(p.type))
        anchor = bool(DB_ANCHOR.search(body))
        self.part.bodies[nid] = FuncBody(
            frozenset(set(idents[:MAX_IDENTS]) | extra), anchor, bool(WRITE_VERB.search(body)))
        self._ownership(nid, fn)
        self._query_sites(nid, fn)
        self._mapper(nid, fn)

    def _ownership(self, nid: str, fn: Func) -> None:
        names = frozenset(
            p.name for p in fn.params if p.name and (
                p.name in PRINCIPAL_NAMES or PRINCIPAL_PARAM.search(
                    f"{p.type} {p.default} " + " ".join(a.name for a in p.attrs))))
        cmp_rx, flt_rx = _ownership_rx(names)
        for i, line in enumerate(fn.body.splitlines()):
            if len(line) > 600:
                continue
            if cmp_rx.search(line) or flt_rx.search(line):
                ln = (fn.body_line or fn.line) + i
                gid = f"{self.f.path}:{self.nodes[nid].name}#ownership@{ln}"
                self.add_node(self.node(id=gid, kind="guard", name="ownership-check", line=ln,
                                        end=ln, guard_kind="ownership", confidence="inferred",
                                        evidence="principal compared with owner field"
                                        if cmp_rx.search(line) else
                                        "query filtered on the principal's id"))
                self.add_edge("guarded_by", nid, gid, ln, "inferred")
                return  # one ownership guard per function is enough structure

    def _query_sites(self, nid: str, fn: Func) -> None:
        """A call that executes SQL (``execute(``, ``query("SELECT ...")``) is a repository
        node (a DB query site) of its own, so ``unguarded_routes`` can name it as a sink."""
        for c in self.calls_of(fn):
            strong = c.name in EXEC_STRONG
            weak = c.name in EXEC_WEAK and (SQL_VERB.search(c.args)
                                            or DBISH.search(c.qual.rsplit(".", 1)[-1] or ""))
            if not (strong or weak) or not (c.qual or c.name in ("execute", "exec")):
                continue
            sid = f"{nid}@{c.name}:{c.line}"
            self.add_node(self.node(id=sid, kind="repository", name=f"{c.name}@{c.line}",
                                    line=c.line, end=c.line, cls=fn.cls, confidence="syntactic",
                                    evidence=f"call {c.name}(", ))
            self.add_edge("calls", nid, sid, c.line, "syntactic")
            verb = SQL_VERB.search(c.args)
            op = "unknown"
            if verb:
                op = "read" if verb.group(1).lower() == "select" else "write"
            for table in dict.fromkeys(SQL_TABLE.findall(c.args)):
                self.refs.append(Ref("touch", sid, table, c.line, self.f.path,
                                     confidence="syntactic", op=op))

    def _mapper(self, nid: str, fn: Func) -> None:
        for m in MAPPER.finditer(fn.body):
            target = next((g for g in m.groups() if g), "")
            if not target or target[0].islower():
                continue
            for p in fn.params:
                for tok in _type_tokens(p.type):
                    if tok != target:
                        self.refs.append(Ref("maps_to", nid, target, fn.line, self.f.path,
                                             confidence="syntactic", src_name=tok))
            for c in self.calls_of(fn):  # Map<Doc>(dto): the dto is the argument's type
                if c.generics == target:
                    for p in fn.params:
                        if p.name and re.search(rf"\b{re.escape(p.name)}\b", c.args):
                            for tok in _type_tokens(p.type):
                                self.refs.append(Ref("maps_to", nid, target, c.line,
                                                     self.f.path, confidence="syntactic",
                                                     src_name=tok))

    def calls_of(self, fn: Func) -> list[Call]:
        key = fn.qname if not fn.anon else f"{self.f.path}:anon@{fn.line}"
        return [c for c in self.f.calls if c.fn == key]

    # -- routes ----------------------------------------------------------------------

    def routes(self) -> None:
        for fn in self.f.funcs:
            for method, path, line, fw in self._attr_routes(fn):
                self._route(method, path, line, fw, handler=self._id_of(fn),
                            receiver=fn.cls, middleware=[], chain=[])
        for c in self.f.calls:
            self._call_route(c)
        self._dispatch_routes()

    def _dispatch_routes(self) -> None:
        """Routes read off branches on the request path or method (:mod:`.dispatch`): the route
        reaches its synthetic branch function (or, for a table entry, the named handler), and the
        access checks the dispatcher runs before the branch or the branch itself makes guard it."""
        for d in self.f.dispatch:
            handler = f"{self.f.path}:{d.handler}" if d.handler else None
            self._route(d.method, d.path, d.line, "dispatch", handler=handler, receiver=d.cls,
                        middleware=[], chain=[], handler_ref=d.handler_ref, evidence=d.evidence,
                        confidence="inferred")
            rid = self.route_ids[-1]
            for c in self.f.calls if d.dispatcher else ():
                if c.fn in (d.handler, d.dispatcher) and (c.fn == d.handler or c.line < d.line):
                    kind = access_check_kind(c.name)
                    if kind:
                        self.attach_guard(rid, c.name, kind, c.line, "inferred")

    def _id_of(self, fn: Func) -> str:
        return f"{self.f.path}:anon@{fn.line}" if fn.anon else f"{self.f.path}:{fn.qname}"

    def _class_prefix(self, cname: str, lang: str) -> str:
        c = self.class_obj.get(cname)
        if c is None:
            return ""
        for a in c.attrs:
            n = a.name.rsplit(".", 1)[-1].removesuffix("Attribute")
            if (lang == "csharp" and n == "Route") or (lang == "java" and n == "RequestMapping") \
                    or (lang in ("typescript", "javascript") and n == "Controller"):
                p = first_string(a.args)
                if p is not None:
                    if lang == "csharp":
                        stem = cname.removesuffix("Controller").lower()
                        p = p.replace("[controller]", stem)
                    return p
        return ""

    def _attr_routes(self, fn: Func) -> list[tuple[str, str, int, str]]:
        lang = self.f.lang
        out: list[tuple[str, str, int, str]] = []
        prefix = self._class_prefix(fn.cls, lang) if fn.cls else ""
        for a in fn.attrs:
            n = a.name.rsplit(".", 1)[-1].removesuffix("Attribute")
            if lang == "csharp":
                if n.startswith("Http") and n[4:].upper() in {v.upper() for v in VERBS}:
                    p = first_string(a.args) or ""
                    p = p.replace("[action]", fn.name.lower())
                    out.append((n[4:].upper(), join_path(prefix, p), a.line or fn.line,
                                "aspnet"))
                elif n == "Route" and fn.cls:
                    out.append(("ANY", join_path(prefix, first_string(a.args) or ""),
                                a.line or fn.line, "aspnet"))
            elif lang == "java":
                if n.endswith("Mapping") and n != "RequestMapping" and n[:-7].upper() in {
                        v.upper() for v in VERBS}:
                    p = first_string(a.args) or ""
                    out.append((n[:-7].upper(), join_path(prefix, p), a.line or fn.line,
                                "spring"))
                elif n == "RequestMapping" and fn.cls:
                    m = re.search(r"RequestMethod\.(\w+)", a.args)
                    out.append((m.group(1).upper() if m else "ANY",
                                join_path(prefix, first_string(a.args) or ""),
                                a.line or fn.line, "spring"))
            elif lang in ("typescript", "javascript"):
                if n in ("Get", "Post", "Put", "Patch", "Delete", "Options", "Head", "All") \
                        and fn.cls and "Controller" in {x.name.rsplit(".", 1)[-1]
                                                        for x in self.class_obj[
                                                            fn.cls].attrs}:
                    out.append((n.upper(), join_path(prefix, first_string(a.args) or ""),
                                a.line or fn.line, "nest"))
            elif lang == "python":
                short = a.name.rsplit(".", 1)[-1]
                if short in VERBS and "." in a.name and first_string(a.args) is not None:
                    out.append((short.upper(), first_string(a.args) or "", a.line or fn.line,
                                self._py_framework()))
                elif short == "route" and first_string(a.args) is not None:
                    methods = _methods_of(a.args)
                    for verb in (methods or ["GET"]):
                        out.append((verb.upper(), first_string(a.args) or "",
                                    a.line or fn.line, "flask"))
        return out

    def _py_framework(self) -> str:
        imps = " ".join(self.f.imports).lower()
        if "fastapi" in imps:
            return "fastapi"
        if "flask" in imps:
            return "flask"
        return "python"

    def _route(self, method: str, path: str, line: int, fw: str, *, handler: str | None,
               receiver: str, middleware: list[tuple[str, str, str, str]],
               chain: list[tuple[str, str]], handler_ref: tuple[str, str] | None = None,
               guard_args: str = "", evidence: str = "", confidence: str = "syntactic") -> None:
        rid = f"{self.f.path}:{method} {path or '/'}"
        if rid in self.nodes:
            rid = f"{rid}@{line}"
        self.add_node(self.node(id=rid, kind="route", name=f"{method} {path or '/'}",
                                line=line, end=line, method=method, route=path or "/",
                                framework=fw, cls=receiver, confidence=confidence,
                                evidence=evidence or f"{fw} route"))
        self.route_ids.append(rid)
        if handler is not None and handler in self.nodes:
            self.add_edge("routes_to", rid, handler, line, "syntactic")
            self.handler_ids.add(handler)
            self.nodes[handler] = Node(**{**self.nodes[handler].__dict__, "kind": "handler",
                                          "confidence": self.conf("syntactic"),
                                          "evidence": f"bound to {method} {path or '/'}"})
        elif handler_ref is not None:
            name, qual = handler_ref
            self.refs.append(Ref("routes_to", rid, name, line, self.f.path, qual=qual,
                                 confidence="inferred"))
        for gname, gkind, gconf, _src in middleware:
            self.attach_guard(rid, gname, gkind, line, gconf)
        for cname, cargs in chain:
            for gname, gkind, gconf in self._chain_guards(cname, cargs):
                self.attach_guard(rid, gname, gkind, line, gconf)

    def _chain_guards(self, name: str, args: str) -> list[tuple[str, str, str]]:
        lang = self.f.lang
        if lang == "csharp":
            if name == "RequireAuthorization":
                return [(name, "authz" if args.strip() else "authn", "syntactic")]
            if name == "AllowAnonymous":
                return [(name, "anonymous", "syntactic")]
        if lang == "php" and name in ("middleware", "can", "withoutMiddleware"):
            if name == "withoutMiddleware":
                return [(name, "anonymous", "syntactic")]
            out: list[tuple[str, str, str]] = []
            vals = [first_string(a) or a for a in split_args(args)] if args else []
            for v in vals:
                head = str(v).split(":", 1)[0]
                if name == "can":
                    out.append((f"can:{v}", "authz", "syntactic"))
                elif head in ("auth", "auth.basic", "sanctum", "passport", "jwt", "verified"):
                    if head != "verified":
                        out.append((str(v), "authn", "syntactic"))
                elif head in ("can", "role", "permission", "ability", "abilities", "admin"):
                    out.append((str(v), "authz", "syntactic"))
                elif looks_like_guard(head):
                    kind, conf = guard_kind_for(head, args)
                    out.append((str(v), kind, conf))
            return out
        return []

    def _middleware(self, args: list[str], *, skip_first: bool) -> list[tuple[str, str, str, str]]:
        """Guard-like middleware among the non-first, non-last call arguments."""
        out: list[tuple[str, str, str, str]] = []
        for a in args:
            names = re.findall(r"(?:preHandler|onRequest|preValidation|beforeHandler)\s*:\s*"
                               r"\[?([\w.]+)", a) if "{" in a else \
                [re.split(r"[(\s]", a, maxsplit=1)[0]] if re.match(r"[\w.]+", a) else []
            for nm in names:
                if nm and looks_like_guard(nm):
                    kind, conf = guard_kind_for(nm, a)
                    out.append((nm.rsplit(".", 1)[-1], kind, conf, "arg"))
        return out

    def _call_route(self, c: Call) -> None:
        lang = self.f.lang
        args = split_args(c.args)
        recv = c.qual.rsplit(".", 1)[-1]
        if lang in ("typescript", "javascript"):
            self._express(c, args, recv)
        elif lang == "csharp":
            self._minimal_api(c, args, recv)
        elif lang == "php":
            self._laravel(c, args)
        elif lang == "python":
            self._python_call(c, args)

    # Express and Fastify ----------------------------------------------------------------
    def _express(self, c: Call, args: list[str], recv: str) -> None:
        if c.name == "use" and recv:
            self._use(c, args, recv)
            return
        if c.name == "route" and args and first_string(args[0]) is not None and c.chain:
            path = first_string(args[0]) or ""
            for verb, vargs in c.chain:
                if verb in VERBS:
                    vs = split_args(vargs)
                    self._express_route(verb, path, c, vs, recv)
            return
        verb = c.name if c.name in VERBS or c.name == "all" else ""
        if not verb or not recv or not args or first_string(args[0]) is None or len(args) < 2:
            return
        if not re.search(r"(app|router|route|routes|server|fastify|api|express|r)$|Router$|App$",
                         recv, re.IGNORECASE):
            return
        self._express_route(verb, first_string(args[0]) or "", c, args[1:], recv)

    def _express_route(self, verb: str, path: str, c: Call, rest: list[str], recv: str) -> None:
        middle, last = rest[:-1], rest[-1] if rest else ""
        handler, href = None, None
        if c.inline and not re.match(r"^[\w.]+$", last.strip()):
            handler = f"{self.f.path}:anon@{c.inline[-1]}"
        else:
            name = re.split(r"[(\s]", last.strip(), maxsplit=1)[0]
            if name and re.match(r"^[\w.]+$", name):
                href = (name.rsplit(".", 1)[-1], name.rsplit(".", 1)[0] if "." in name else "")
        mw = self._middleware(middle, skip_first=False)
        self._route(verb.upper() if verb != "all" else "ANY", path, c.line, "express",
                    handler=handler, receiver=recv, middleware=mw, chain=[], handler_ref=href)

    def _use(self, c: Call, args: list[str], recv: str) -> None:
        prefix = ""
        rest = args
        if args and first_string(args[0]) is not None:
            prefix, rest = first_string(args[0]) or "", args[1:]
        for a in rest:
            nm = re.split(r"[(\s]", a, maxsplit=1)[0]
            if nm and re.match(r"^[\w.]+$", nm) and looks_like_guard(nm):
                kind, conf = guard_kind_for(nm, a)
                gid = self.guard_placeholder(nm.rsplit(".", 1)[-1], kind, c.line, conf)
                self.part.global_guards.append(GlobalGuard(gid, self.f.path, c.line, prefix, recv))

    # ASP.NET minimal APIs -----------------------------------------------------------------
    def _minimal_api(self, c: Call, args: list[str], recv: str) -> None:
        if c.name == "UseMiddleware" and c.generics and looks_like_guard(c.generics):
            kind, conf = guard_kind_for(c.generics, "")
            gid = self.guard_placeholder(c.generics, kind, c.line, conf)
            self.part.global_guards.append(GlobalGuard(gid, self.f.path, c.line, "", ""))
            return
        if c.name == "MapGroup":
            if c.assigned:
                base = self.group_prefix.get(recv, "")
                self.group_prefix[c.assigned] = join_path(base, first_string(c.args) or "")
            for cname, cargs in c.chain:
                for gname, gkind, gconf in self._chain_guards(cname, cargs):
                    if c.assigned and gkind != "anonymous":
                        gid = self.guard_placeholder(gname, gkind, c.line, gconf)
                        self.part.global_guards.append(GlobalGuard(
                            gid, self.f.path, c.line,
                            self.group_prefix.get(c.assigned, first_string(c.args) or ""),
                            c.assigned))
            return
        mapped = {"MapGet": "GET", "MapPost": "POST", "MapPut": "PUT", "MapPatch": "PATCH",
                  "MapDelete": "DELETE", "MapMethods": "ANY"}.get(c.name)
        if not mapped or not args or first_string(args[0]) is None:
            return
        last = args[-1] if len(args) > 1 else ""
        handler, href = None, None
        if c.inline and not re.match(r"^[\w.]+$", last.strip()):
            handler = f"{self.f.path}:anon@{c.inline[-1]}"
        else:
            name = last.strip()
            if re.match(r"^[\w.]+$", name):
                href = (name.rsplit(".", 1)[-1], name.rsplit(".", 1)[0] if "." in name else "")
        self._route(mapped, join_path(self.group_prefix.get(recv, ""), first_string(args[0]) or ""),
                    c.line, "aspnet", handler=handler, receiver=recv, middleware=[],
                    chain=c.chain, handler_ref=href)

    # Laravel ---------------------------------------------------------------------------
    def _laravel(self, c: Call, args: list[str]) -> None:
        if c.qual.rsplit("::", 1)[-1].rsplit(".", 1)[-1] != "Route":
            if c.name == "authorize" or (c.name == "authorize" and "Gate" in c.qual):
                pass
            return
        if c.name in ("middleware", "group", "prefix", "controller"):
            if any(n in ("group",) for n, _ in c.chain) or c.name == "group":
                self._mark_unresolved(f"{self.f.path}:Route", c.line, "Laravel route group")
            return
        verb = c.name if c.name in VERBS else ("ANY" if c.name in ("any", "match") else "")
        if c.name in ("resource", "apiResource"):
            verb = "ANY"
        if not verb or not args or first_string(args[0]) is None:
            return
        path = first_string(args[0]) or ""
        href = None
        if len(args) > 1:
            a = args[1]
            m = re.match(r"\[\s*([\w\\]+)::class\s*,\s*['\"](\w+)['\"]", a)
            if m:
                href = (m.group(2), m.group(1).rsplit("\\", 1)[-1])
            else:
                s = first_string(a)
                if s and "@" in s:
                    cls, _, meth = s.partition("@")
                    href = (meth, cls.rsplit("\\", 1)[-1])
                elif c.name in ("resource", "apiResource"):
                    m2 = re.match(r"([\w\\]+)::class", a)
                    if m2:
                        href = (m2.group(1).rsplit("\\", 1)[-1], "")
        self._route(verb.upper(), "/" + path.lstrip("/"), c.line, "laravel", handler=None,
                    receiver="Route", middleware=[], chain=c.chain, handler_ref=href)

    # Python calls: Django urls, add_url_rule, FastAPI(dependencies=) ------------------------
    def _python_call(self, c: Call, args: list[str]) -> None:
        if c.name in ("path", "re_path", "url") and not c.qual and len(args) >= 2 \
                and first_string(args[0]) is not None and not c.fn:
            view = args[1].strip()
            name = re.sub(r"\.as_view\(.*\)$", "", view)
            if not re.match(r"^[\w.]+$", name) or view.startswith("include"):
                return
            self._route("ANY", "/" + (first_string(args[0]) or "").lstrip("/^").rstrip("$"),
                        c.line, "django", handler=None, receiver="",
                        middleware=[], chain=[],
                        handler_ref=(name.rsplit(".", 1)[-1],
                                     name.rsplit(".", 1)[0] if "." in name else ""))
        elif c.name == "add_url_rule" and args and first_string(args[0]) is not None:
            m = re.search(r"view_func\s*=\s*([\w.]+)", c.args)
            methods = _methods_of(c.args)
            name = m.group(1) if m else ""
            for meth in (methods or ["GET"]):
                self._route(meth.upper(), first_string(args[0]) or "", c.line, "flask",
                            handler=None, receiver=c.qual, middleware=[], chain=[],
                            handler_ref=(name.rsplit(".", 1)[-1], "") if name else None)
        elif c.name in ("FastAPI", "APIRouter") and "dependencies" in c.args:
            for m in PY_MODEL_DEFAULT_GUARD.finditer(c.args):
                nm = m.group(1) or m.group(2)
                if looks_like_guard(nm):
                    kind, conf = guard_kind_for(nm, "")
                    gid = self.guard_placeholder(nm.rsplit(".", 1)[-1], kind, c.line, conf)
                    self.part.global_guards.append(GlobalGuard(
                        gid, self.f.path, c.line, "", c.assigned))
        elif c.name == "register_blueprint":
            pass

    # -- guards on functions -----------------------------------------------------------

    def function_guards(self) -> None:
        f = self.f
        for fn in f.funcs:
            nid = self._id_of(fn)
            if nid not in self.nodes:
                continue
            for a in fn.attrs:
                for gname, gkind, gconf in guard_attr(a, f.lang):
                    self.attach_guard(nid, gname, gkind, a.line or fn.line, gconf)
                short = a.name.rsplit(".", 1)[-1]
                if f.lang == "python":
                    if short in ("before_request", "before_app_request") and (
                            looks_like_guard(fn.name) or "abort(" in fn.body
                            or "session" in fn.body or "token" in fn.body):
                        kind, conf = guard_kind_for(fn.name, "")
                        gid = self.guard_placeholder(fn.name, kind, fn.line, conf)
                        self.part.global_guards.append(GlobalGuard(
                            gid, f.path, fn.line, "", a.name.rsplit(".", 1)[0]))
                    for m in PY_MODEL_DEFAULT_GUARD.finditer(a.args):  # dependencies=[Depends(x)]
                        nm = m.group(1) or m.group(2)
                        if looks_like_guard(nm):
                            kind, conf = guard_kind_for(nm, "")
                            self.attach_guard(nid, nm.rsplit(".", 1)[-1], kind,
                                              a.line or fn.line, conf)
            for p in fn.params:  # Depends(get_current_user), [Authorize] on a parameter
                for m in PY_MODEL_DEFAULT_GUARD.finditer(f"{p.type} {p.default}"):
                    nm = m.group(1) or m.group(2)
                    if looks_like_guard(nm):
                        kind, conf = guard_kind_for(nm, "")
                        self.attach_guard(nid, nm.rsplit(".", 1)[-1], kind, fn.line, conf)
                for a in p.attrs:
                    for gname, gkind, gconf in guard_attr(a, f.lang):
                        self.attach_guard(nid, gname, gkind, a.line or fn.line, gconf)
            if f.lang == "php":
                for c in self.calls_of(fn):
                    if c.name in ("authorize", "can", "denies", "allows") and (
                            "$this" in c.qual or "Gate" in c.qual or "$user" in c.qual):
                        self.attach_guard(nid, c.name, "authz", c.line, "syntactic")

    # -- references (calls, dtos, models) ----------------------------------------------

    def references(self) -> None:
        f = self.f
        for fn in f.funcs:
            nid = self._id_of(fn)
            if nid not in self.nodes:
                continue
            for c in self.calls_of(fn):
                if len(self.refs) < MAX_REFS_PER_FILE and c.name:
                    self.refs.append(Ref("call", nid, c.name, c.line, f.path, qual=c.qual,
                                         cls=fn.cls, confidence="inferred"))
                    self.part.callsites.append(CallSite(nid, c.name, c.qual, c.line))
            seen: set[str] = set()
            for text in [fn.ret, *[p.type for p in fn.params]]:
                for tok in _type_tokens(text):
                    if tok not in seen and len(self.refs) < MAX_REFS_PER_FILE:
                        seen.add(tok)
                        self.refs.append(Ref("uses_dto", nid, tok, fn.line, f.path,
                                             confidence="syntactic"))
        # module-level calls that are not routes still count as call sites of the file
        for c in f.calls:
            if not c.fn and c.name in ("define", "model") and f.lang in ("typescript",
                                                                        "javascript"):
                nm = first_string(c.args)
                if nm and (c.name == "define" or "mongoose" in c.qual.lower()):
                    eid = f"{f.path}:{nm}"
                    self.add_node(self.node(id=eid, kind="entity", name=nm, line=c.line,
                                            end=c.line,
                                            evidence=f"{c.qual}.{c.name}('{nm}')"))
                    self.part.aliases.append((nm, nm))
        for tpl in f.config_keys:
            key, line = tpl
            cid = f"{f.path}:{key}"
            self.add_node(self.node(id=cid, kind="config", name=key, line=line, end=line,
                                    evidence="config key"))
        if f.lang == "csharp":
            for c in f.calls:
                if c.name in ("AddAuthorization", "AddAuthorizationBuilder") and (
                        "FallbackPolicy" in c.args or "RequireAuthenticatedUser" in c.args):
                    self._mark_unresolved(f"{f.path}:Program", c.line,
                                          "ASP.NET authorization fallback policy")
        if f.lang == "java":
            for fn in f.funcs:
                if "SecurityFilterChain" in fn.ret or any(
                        a.name.endswith("Bean") for a in fn.attrs) and "HttpSecurity" in " ".join(
                            p.type for p in fn.params):
                    self._mark_unresolved(self._id_of(fn), fn.line, "SecurityFilterChain")
        if f.lang == "python" and f.path.endswith("settings.py"):
            if re.search(r"DEFAULT_PERMISSION_CLASSES|MIDDLEWARE", f.text):
                line = next((i for i, ln in enumerate(f.text.splitlines(), 1)
                             if "DEFAULT_PERMISSION_CLASSES" in ln or ln.startswith("MIDDLEWARE")),
                            1)
                self._mark_unresolved(f"{f.path}:settings", line, "Django settings")

    def drop_unbound_anon(self) -> None:
        """An anonymous function is a node only as a route's handler; the calls inside the
        others still count for the function that holds them (a literal passed as a callback
        is not a unit anyone can call)."""
        bound = {e.dst for e in self.edges if e.kind == "routes_to"}
        dead = {i for i in self.nodes if _ANON_ID.search(i) and i not in bound}
        dead |= {i for i in self.nodes if any(i.startswith(d + "@") for d in dead)}
        if not dead:
            return
        for i in dead:
            del self.nodes[i]
            self.part.bodies.pop(i, None)
        self.edges = {e for e in self.edges if e.src not in dead and e.dst not in dead}
        self.refs = [r for r in self.refs if r.src not in dead]
        self.part.callsites = [c for c in self.part.callsites if c.fn not in dead]

    def finish(self) -> FilePart:
        self.drop_unbound_anon()
        self.part.nodes = sorted(self.nodes.values())
        self.part.edges = sorted(self.edges)
        self.part.refs = [replace(r, confidence="lexical") for r in self.refs] \
            if self.lexical else self.refs
        return self.part


def build_part(f: FileFacts, *, lexical: bool, extractor: str, dispatch: bool = False
               ) -> FilePart:
    """The :class:`FilePart` of one file's facts. ``dispatch`` also reads routes off branches on
    the request path or method (Blue v2.1; :mod:`.dispatch`)."""
    if dispatch:
        dispatch_mod.rewrite(f)
    b = Builder(f, lexical=lexical, extractor=extractor)
    b.classes()
    b.functions()
    b.routes()
    b.function_guards()
    b.references()
    return b.finish()


__all__ = ["Attr", "FilePart", "FuncBody", "build_part", "first_string", "join_path"]
