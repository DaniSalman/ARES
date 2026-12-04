"""Language-neutral facts a collector reads off one source file.

A collector (stdlib ``ast`` for Python, tree-sitter for the other languages, or the lexical
regex fallback) produces :class:`FileFacts`; the conventions layer
(:mod:`ares.blue.tools.code_graph.conventions`) turns facts into graph nodes, edges and
references. Splitting the two keeps the framework knowledge in one place whatever parser
found the facts, so the extractors differ only in how much they can trust what they read.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Attr:
    """A decorator, attribute or annotation: ``name`` as written (dotted for Python
    decorators), ``args`` the raw text between its parentheses."""

    name: str
    args: str = ""
    line: int = 0


@dataclass
class Param:
    type: str
    name: str
    default: str = ""
    attrs: list[Attr] = field(default_factory=list)  # e.g. [FromBody], @Body()


@dataclass
class Call:
    """A call expression. ``chain`` lists the calls chained onto its result
    (``.RequireAuthorization()``, ``->middleware('auth')``) as ``(name, args)``."""

    name: str  # last identifier segment
    qual: str  # the text before it ("" for a bare call)
    args: str
    line: int
    fn: str = ""  # qualified name of the enclosing function ("" at module/class level)
    chain: list[tuple[str, str]] = field(default_factory=list)
    assigned: str = ""  # the variable the result is assigned to (``var g = app.MapGroup(..)``)
    inline: list[int] = field(default_factory=list)  # start lines of function-literal args
    generics: str = ""  # ``Map<Doc>(x)`` -> "Doc"


@dataclass
class Func:
    name: str
    line: int
    end: int
    cls: str = ""  # enclosing class name
    attrs: list[Attr] = field(default_factory=list)
    params: list[Param] = field(default_factory=list)
    ret: str = ""
    body: str = ""
    body_line: int = 0  # line of the first body line
    anon: bool = False  # an anonymous function registered inline (a route callback)

    @property
    def qname(self) -> str:
        return f"{self.cls}.{self.name}" if self.cls else self.name


@dataclass
class Cls:
    name: str
    line: int
    end: int
    kind: str = "class"  # class | interface | record | struct | enum | trait
    bases: list[str] = field(default_factory=list)
    attrs: list[Attr] = field(default_factory=list)
    fields: list[tuple[str, str, int]] = field(default_factory=list)  # (type, name, line)
    aliases: list[str] = field(default_factory=list)  # table names (``__tablename__``, [Table])


@dataclass
class DispatchRoute:
    """A route read off a branch on the request path or method (:mod:`.dispatch`): the HTTP
    method, the path template, the line of the condition, the synthetic branch function that
    handles it (``handler``, a qualified function name) or an unresolved handler name
    (``handler_ref``: name and qualifier, for a dispatch table), why it is a route, and the
    function that holds the branch (``dispatcher``)."""

    method: str
    path: str
    line: int
    handler: str | None
    handler_ref: tuple[str, str] | None
    evidence: str
    dispatcher: str = ""
    cls: str = ""


@dataclass
class FileFacts:
    path: str
    lang: str
    classes: list[Cls] = field(default_factory=list)
    funcs: list[Func] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    config_keys: list[tuple[str, int]] = field(default_factory=list)  # (key, line)
    text: str = ""  # the whole source (kept for conventions that scan it)
    dispatch: list[DispatchRoute] = field(default_factory=list)  # hand-rolled dispatch routes
