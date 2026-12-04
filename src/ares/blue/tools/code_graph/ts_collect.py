"""tree-sitter facts for TypeScript/JavaScript, C#, Java and PHP (the pinned ``graph`` extra).

One generic walker over each grammar's syntax tree, driven by small per-language tables
(:data:`CLASS_TYPES`, :data:`FUNC_TYPES`, :data:`CALL_TYPES`, :data:`LAMBDA_TYPES`). It
produces the same :class:`~ares.blue.tools.code_graph.facts.FileFacts` as the lexical
extractor, only exactly: declaration boundaries, attributes, parameters and calls come from the
parse, not from regular expressions. A file with a syntax error raises, and the builder uses
the lexical extractor for that file. Parsing is reading: nothing is executed or evaluated.
"""

from __future__ import annotations

from typing import Any

from ares.blue.tools.code_graph import extract_lexical as lex
from ares.blue.tools.code_graph import ts_support
from ares.blue.tools.code_graph.facts import Attr, Call, Cls, FileFacts, Func

CLASS_TYPES: dict[str, dict[str, str]] = {
    "csharp": {"class_declaration": "class", "interface_declaration": "interface",
               "struct_declaration": "struct", "record_declaration": "record",
               "record_struct_declaration": "record", "enum_declaration": "enum"},
    "java": {"class_declaration": "class", "interface_declaration": "interface",
             "record_declaration": "record", "enum_declaration": "enum"},
    "typescript": {"class_declaration": "class", "abstract_class_declaration": "class",
                   "interface_declaration": "interface"},
    "php": {"class_declaration": "class", "interface_declaration": "interface",
            "trait_declaration": "trait"},
}
FUNC_TYPES: dict[str, set[str]] = {
    "csharp": {"method_declaration", "constructor_declaration", "local_function_statement"},
    "java": {"method_declaration", "constructor_declaration"},
    "typescript": {"method_definition", "function_declaration", "generator_function_declaration"},
    "php": {"method_declaration", "function_definition"},
}
CALL_TYPES: dict[str, set[str]] = {
    "csharp": {"invocation_expression", "object_creation_expression"},
    "java": {"method_invocation", "object_creation_expression"},
    "typescript": {"call_expression", "new_expression"},
    "php": {"function_call_expression", "member_call_expression", "scoped_call_expression",
            "object_creation_expression"},
}
LAMBDA_TYPES: dict[str, set[str]] = {
    "csharp": {"lambda_expression", "anonymous_method_expression"},
    "java": {"lambda_expression"},
    "typescript": {"arrow_function", "function_expression", "function"},
    "php": {"anonymous_function", "arrow_function"},
}
BODY_TYPES = {"block", "statement_block", "compound_statement", "arrow_expression_clause"}
TOP_DEPTH = 400


def _t(node: Any) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def _inner(node: Any) -> str:
    """The text between the outer parentheses of an arguments/parameters node."""
    s = _t(node)
    if s[:1] in "([" and s[-1:] in ")]":
        return s[1:-1]
    return s


def _line(node: Any) -> int:
    return int(node.start_point[0]) + 1


def _end_line(node: Any) -> int:
    return int(node.end_point[0]) + 1


class _Walker:
    def __init__(self, lang: str, text: str, path: str) -> None:
        self.lang = lang
        self.lg = "typescript" if lang == "javascript" else lang
        self.f = FileFacts(path, lang, text=text)
        self.lines = text.splitlines()
        self.src = text.encode("utf-8")
        self.class_by_name: dict[str, Cls] = {}

    # -- attributes ------------------------------------------------------------------

    def attrs_of(self, node: Any) -> list[Attr]:
        out: list[Attr] = []
        for child in node.children:
            out += self.attr_node(child)
        return out

    def attr_node(self, child: Any) -> list[Attr]:
        t, lg = child.type, self.lg
        if lg == "csharp" and t == "attribute_list":
            return lex.parse_attr_items(_t(child).strip()[1:-1].split(":", 1)[-1]
                                        if _t(child).strip().startswith("[return") else
                                        _t(child).strip()[1:-1], _line(child))
        if lg == "php" and t == "attribute_list":
            return lex.parse_attr_items(_t(child).strip()[2:-1], _line(child))
        if lg == "java" and t == "modifiers":
            out: list[Attr] = []
            for a in child.children:
                if a.type in ("marker_annotation", "annotation"):
                    out.append(Attr(_t(a.child_by_field_name("name")),
                                    _inner(a.child_by_field_name("arguments")).strip()
                                    if a.child_by_field_name("arguments") is not None else "",
                                    _line(a)))
            return out
        if lg == "typescript" and t == "decorator":
            call = next((c for c in child.children if c.type in ("call_expression",
                                                                "identifier",
                                                                "member_expression")), None)
            if call is None:
                return []
            if call.type == "call_expression":
                return [Attr(_t(call.child_by_field_name("function")),
                             _inner(call.child_by_field_name("arguments")).strip(),
                             _line(child))]
            return [Attr(_t(call), "", _line(child))]
        return []

    # -- walking ---------------------------------------------------------------------

    def run(self, root: Any) -> FileFacts:
        self.visit(root, "", "", [], 0)
        return self.f

    def visit(self, node: Any, cls: str, fn: str, pending: list[Attr], depth: int) -> None:
        if depth > TOP_DEPTH:
            raise RecursionError("syntax tree too deep")
        t = node.type
        lg = self.lg
        if t in CLASS_TYPES.get(lg, {}):
            self.class_decl(node, pending, depth)
            return
        if t in FUNC_TYPES.get(lg, set()):
            self.func_decl(node, cls, pending, depth)
            return
        if lg == "typescript" and t == "variable_declarator":
            value = node.child_by_field_name("value")
            if value is not None and value.type in ("arrow_function", "function_expression",
                                                    "function") and not cls and not fn:
                self.arrow_func(node, value, depth)
                return
        if t == "decorator":
            return  # a decorator is an attribute, not a call
        if t in CALL_TYPES.get(lg, set()):
            self.call_decl(node, cls, fn, depth)
            return
        self.children(node, cls, fn, depth)

    def children(self, node: Any, cls: str, fn: str, depth: int) -> None:
        pending: list[Attr] = []
        for child in node.children:
            if self.lg == "typescript" and child.type == "decorator":
                pending += self.attr_node(child)
                continue
            if child.type in ("comment", "line_comment", "block_comment"):
                continue
            if cls and self.field_decl(child, cls):
                pending = []
                continue
            self.visit(child, cls, fn, pending if child.type in (
                *CLASS_TYPES.get(self.lg, {}), "export_statement", "class_body",
                *FUNC_TYPES.get(self.lg, set()), "abstract_class_declaration") else [],
                depth + 1)
            if child.is_named:  # an `export` keyword between decorators and class keeps them
                pending = []

    # -- declarations ----------------------------------------------------------------

    def class_decl(self, node: Any, pending: list[Attr], depth: int) -> None:
        name_node = node.child_by_field_name("name")
        if name_node is None:
            self.children(node, "", "", depth)
            return
        name = _t(name_node)
        body = node.child_by_field_name("body")
        tail = self.src[name_node.end_byte:(body.start_byte if body is not None
                                            else node.end_byte)].decode("utf-8", "replace")
        kind = CLASS_TYPES[self.lg][node.type]
        attrs = [*pending, *self.attrs_of(node)]
        c = Cls(name, _line(name_node) if not attrs else _line(name_node), _end_line(node),
                kind, lex._bases(self.lg, tail), attrs)
        c.line = _line(name_node)
        if kind == "record" and node.child_by_field_name("parameters") is not None:
            for p in lex.parse_params(self.lg, _inner(node.child_by_field_name("parameters"))):
                c.fields.append((p.type, p.name, c.line))
        self.f.classes.append(c)
        self.class_by_name[name] = c
        if body is not None:
            self.children(body, name, "", depth + 1)

    def func_decl(self, node: Any, cls: str, pending: list[Attr], depth: int) -> None:
        name_node = node.child_by_field_name("name")
        name = _t(name_node) if name_node is not None else ""
        if not name:
            self.children(node, cls, "", depth)
            return
        params_node = node.child_by_field_name("parameters")
        body = node.child_by_field_name("body")
        ret = ""
        for field in ("returns", "type", "return_type"):
            r = node.child_by_field_name(field)
            if r is not None and not (self.lg == "java" and field == "type" and False):
                ret = _t(r).lstrip(":").strip()
                break
        body_text, body_line = "", _line(name_node)
        end = _end_line(node)
        if body is not None and body.type in BODY_TYPES:
            first, last = _line(body), _end_line(body)
            if last > first:
                body_text = "\n".join(self.lines[first:last])
            body_line = first + 1
        elif body is not None:  # expression-bodied: the expression is the body
            body_text, body_line = _t(body), _line(body)
        attrs = [*pending, *self.attrs_of(node)]
        fn = Func(name, _line(name_node), end, cls, attrs,
                  lex.parse_params(self.lg, _inner(params_node)) if params_node is not None
                  else [], ret, body_text, body_line)
        self.f.funcs.append(fn)
        if params_node is not None:  # decorators on parameters: [FromBody], @Body()
            self.param_attrs(fn, params_node)
        if body is not None:
            self.walk_calls(body, cls, fn.qname, depth + 1)

    def param_attrs(self, fn: Func, params_node: Any) -> None:
        if self.lg != "typescript":
            return
        by_name = {p.name: p for p in fn.params}
        for prm in params_node.children:
            nm = prm.child_by_field_name("pattern")
            if nm is None:
                continue
            tgt = by_name.get(_t(nm).lstrip("."))
            if tgt is not None:
                for d in prm.children:
                    if d.type == "decorator":
                        tgt.attrs += self.attr_node(d)

    def arrow_func(self, decl: Any, value: Any, depth: int) -> None:
        name_node = decl.child_by_field_name("name")
        if name_node is None:
            return
        params = value.child_by_field_name("parameters")
        body = value.child_by_field_name("body")
        fn = Func(_t(name_node), _line(name_node), _end_line(decl), "", [],
                  lex.parse_params(self.lg, _inner(params)) if params is not None else [], "",
                  "\n".join(self.lines[_line(body):_end_line(body)])
                  if body is not None and body.type in BODY_TYPES and _end_line(body) > _line(
                      body) else "", _line(body) + 1 if body is not None else _line(decl))
        self.f.funcs.append(fn)
        if body is not None:
            self.walk_calls(body, "", fn.qname, depth + 1)

    def field_decl(self, child: Any, cls: str) -> bool:
        lg, t = self.lg, child.type
        c = self.class_by_name.get(cls)
        if c is None:
            return False
        typ = name = ""
        if lg == "csharp" and t == "field_declaration":
            var = next((x for x in child.children if x.type == "variable_declaration"), None)
            if var is not None:
                typ = _t(var.child_by_field_name("type"))
                decl = next((x for x in var.children if x.type == "variable_declarator"), None)
                name = _t(decl.child_by_field_name("name")) if decl is not None else ""
        elif lg == "csharp" and t == "property_declaration":
            typ, name = _t(child.child_by_field_name("type")), _t(
                child.child_by_field_name("name"))
        elif lg == "java" and t == "field_declaration":
            typ = _t(child.child_by_field_name("type"))
            decl = child.child_by_field_name("declarator")
            name = _t(decl.child_by_field_name("name")) if decl is not None else ""
        elif lg == "typescript" and t in ("public_field_definition", "property_signature"):
            typ = _t(child.child_by_field_name("type")).lstrip(":").strip()
            name = _t(child.child_by_field_name("name"))
        elif lg == "php" and t == "property_declaration":
            typ = _t(child.child_by_field_name("type"))
            el = next((x for x in child.children if x.type == "property_element"), None)
            name = _t(el.child_by_field_name("name")).lstrip("$") if el is not None else ""
        else:
            return False
        if name:
            c.fields.append((typ.strip(), name.strip(), _line(child)))
        return True

    # -- calls -----------------------------------------------------------------------

    def walk_calls(self, node: Any, cls: str, fn: str, depth: int) -> None:
        """Calls (and nested function literals) below ``node``, owned by ``fn``."""
        self.visit(node, cls, fn, [], depth)

    def decompose(self, node: Any) -> tuple[str, str, str, str, Any | None]:
        """``(name, qual, args, generics, arguments node)`` of a call node."""
        lg, t = self.lg, node.type
        args = node.child_by_field_name("arguments")
        if t in ("object_creation_expression", "new_expression"):
            typ = node.child_by_field_name("type") or node.child_by_field_name("constructor")
            if typ is None:
                typ = next((c for c in node.children if c.type in ("name", "qualified_name",
                                                                  "identifier")), None)
            text = _t(typ)
            gen = ""
            if "<" in text:
                text, _, rest = text.partition("<")
                gen = rest.rsplit(">", 1)[0]
            parts = text.replace("\\", ".").split(".")
            return parts[-1].strip(), ".".join(parts[:-1]), _inner(args) if args else "", gen, args
        if lg == "csharp":
            fnode = node.child_by_field_name("function")
            return self._split_callee(fnode, "expression", "name", args)
        if lg == "java":
            obj = node.child_by_field_name("object")
            name = _t(node.child_by_field_name("name"))
            return name, _t(obj), _inner(args) if args else "", "", args
        if lg == "typescript":
            fnode = node.child_by_field_name("function")
            return self._split_callee(fnode, "object", "property", args)
        # php
        if t == "function_call_expression":
            fnode = node.child_by_field_name("function")
            return _t(fnode).rsplit("\\", 1)[-1], "", _inner(args) if args else "", "", args
        qual_node = node.child_by_field_name("object") or node.child_by_field_name("scope")
        return (_t(node.child_by_field_name("name")), _t(qual_node),
                _inner(args) if args else "", "", args)

    def _split_callee(self, fnode: Any, obj_field: str, name_field: str, args: Any
                      ) -> tuple[str, str, str, str, Any | None]:
        arg_text = _inner(args) if args is not None else ""
        if fnode is None:
            return "", "", arg_text, "", args
        if fnode.type in ("member_access_expression", "member_expression"):
            name_node = fnode.child_by_field_name(name_field)
            name = _t(name_node)
            gen = ""
            if name_node is not None and name_node.type == "generic_name":
                ident = next((c for c in name_node.children if c.type == "identifier"), None)
                targs = next((c for c in name_node.children if c.type == "type_argument_list"),
                             None)
                name, gen = _t(ident), _inner(targs).strip("<>") if targs is not None else ""
                gen = _t(targs)[1:-1] if targs is not None else ""
            return name, _t(fnode.child_by_field_name(obj_field)), arg_text, gen, args
        if fnode.type == "generic_name":
            ident = next((c for c in fnode.children if c.type == "identifier"), None)
            targs = next((c for c in fnode.children if c.type == "type_argument_list"), None)
            return _t(ident), "", arg_text, _t(targs)[1:-1] if targs is not None else "", args
        return _t(fnode), "", arg_text, "", args

    def chain_of(self, node: Any) -> tuple[list[tuple[str, str]], Any]:
        """Calls chained onto ``node``'s result (``.RequireAuthorization()``), and the
        outermost call node (to find an assignment target)."""
        chain: list[tuple[str, str]] = []
        cur = node
        lg = self.lg
        while True:
            parent = cur.parent
            if parent is None:
                break
            outer = None
            if lg == "csharp" and parent.type == "member_access_expression" and parent.parent \
                    is not None and parent.parent.type == "invocation_expression" \
                    and parent.child_by_field_name("expression").id == cur.id \
                    and parent.parent.child_by_field_name("function").id == parent.id:
                outer = parent.parent
            elif lg == "typescript" and parent.type == "member_expression" and parent.parent \
                    is not None and parent.parent.type == "call_expression" \
                    and parent.child_by_field_name("object").id == cur.id \
                    and parent.parent.child_by_field_name("function").id == parent.id:
                outer = parent.parent
            elif lg == "php" and parent.type == "member_call_expression" \
                    and parent.child_by_field_name("object").id == cur.id:
                outer = parent
            elif lg == "java" and parent.type == "method_invocation" \
                    and parent.child_by_field_name("object") is not None \
                    and parent.child_by_field_name("object").id == cur.id:
                outer = parent
            if outer is None:
                break
            name, _q, args, _g, _n = self.decompose(outer)
            chain.append((name, args.strip()))
            cur = outer
        return chain, cur

    def assigned_to(self, top: Any) -> str:
        p = top.parent
        for _ in range(3):
            if p is None:
                return ""
            if p.type in ("variable_declarator", "assignment_expression"):
                tgt = p.child_by_field_name("name") or p.child_by_field_name("left")
                return _t(tgt).lstrip("$")
            if p.type in ("equals_value_clause", "await_expression", "parenthesized_expression"):
                p = p.parent
                continue
            return ""
        return ""

    def call_decl(self, node: Any, cls: str, fn: str, depth: int) -> None:
        name, qual, args, gen, args_node = self.decompose(node)
        if name and name not in lex.CALL_KEYWORDS:
            chain, top = self.chain_of(node)
            call = Call(name, qual.strip(), args[:lex.MAX_ARGS_CHARS], _line(
                node.child_by_field_name("name") or node), fn, chain,
                self.assigned_to(top), [], gen.strip())
            if args_node is not None:
                for arg in args_node.children:
                    lit = arg
                    if arg.type in ("argument",) and arg.child_count:
                        lit = next((c for c in arg.children if c.type in LAMBDA_TYPES.get(
                            self.lg, set())), arg)
                    if lit.type in LAMBDA_TYPES.get(self.lg, set()):
                        call.inline.append(_line(lit))
            self.f.calls.append(call)
        # children: the callee expression and the arguments (nested calls, function literals)
        for child in node.children:
            self.call_child(child, cls, fn, node, depth + 1)

    def call_child(self, child: Any, cls: str, fn: str, call: Any, depth: int) -> None:
        lit = child
        if child.type == "argument" and child.child_count:
            lit = next((c for c in child.children if c.type in LAMBDA_TYPES.get(self.lg,
                                                                              set())), child)
        is_arg_container = child.type in ("arguments", "argument_list")
        if is_arg_container:
            for arg in child.children:
                self.call_arg(arg, cls, fn, depth)
            return
        if lit.type in LAMBDA_TYPES.get(self.lg, set()):
            self.call_arg(lit, cls, fn, depth)
            return
        self.visit(child, cls, fn, [], depth)

    def call_arg(self, arg: Any, cls: str, fn: str, depth: int) -> None:
        lit = arg
        if arg.type == "argument" and arg.child_count:
            lit = next((c for c in arg.children if c.type in LAMBDA_TYPES.get(self.lg, set())),
                       arg)
        if lit.type in LAMBDA_TYPES.get(self.lg, set()):
            line = _line(lit)
            if not any(f.anon and f.line == line for f in self.f.funcs):
                body = lit.child_by_field_name("body")
                anon = Func("<anon>", line, _end_line(lit), "",
                            body=_t(lit), body_line=line, anon=True)
                self.f.funcs.append(anon)
            anon_id = f"{self.f.path}:anon@{line}"
            body = lit.child_by_field_name("body") or lit
            for child in body.children if body is not lit else lit.children:
                self.visit(child, cls, anon_id, [], depth + 1)
            return
        self.visit(arg, cls, fn, [], depth + 1)


def collect(lang: str, text: str, path: str) -> FileFacts:
    """Facts of one file from its tree-sitter parse (raises on a syntax error)."""
    parser = ts_support.parser_for("tsx" if path.endswith(".tsx") else lang)
    if parser is None:
        raise RuntimeError(f"tree-sitter has no grammar for {lang}")
    tree = parser.parse(text.encode("utf-8"))
    if tree.root_node.has_error:
        raise ValueError(f"{path}: syntax error")
    return _Walker(lang, text, path).run(tree.root_node)
