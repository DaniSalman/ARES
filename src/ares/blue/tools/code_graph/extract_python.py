"""Python facts from the standard library ``ast`` (always available, ``syntactic``).

Parsing is reading: the source is never executed, imported or evaluated. A ``SyntaxError``
propagates so the builder marks the file unparsed and falls back to the lexical extractor.
"""

from __future__ import annotations

import ast

from ares.blue.tools.code_graph.facts import Attr, Call, Cls, FileFacts, Func, Param

LANG = "python"


def _seg(text: str, node: ast.AST | None) -> str:
    if node is None:
        return ""
    seg = ast.get_source_segment(text, node)
    if seg is not None:
        return " ".join(seg.split())
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001
        return ""


def _args_text(text: str, call: ast.Call) -> str:
    parts = [_seg(text, a) for a in call.args]
    parts += [f"{k.arg}={_seg(text, k.value)}" if k.arg else f"**{_seg(text, k.value)}"
              for k in call.keywords]
    return ", ".join(p for p in parts if p)


def _attr_of(text: str, dec: ast.expr) -> Attr:
    if isinstance(dec, ast.Call):
        return Attr(_seg(text, dec.func), _args_text(text, dec), dec.lineno)
    return Attr(_seg(text, dec), "", dec.lineno)


class _Collector:
    def __init__(self, text: str, path: str) -> None:
        self.text = text
        self.lines = text.splitlines()
        self.f = FileFacts(path, LANG, text=text)

    # -- walking ---------------------------------------------------------------------

    def module(self, tree: ast.Module) -> FileFacts:
        for node in ast.iter_child_nodes(tree):
            self.stmt(node, cls="", fn="")
        return self.f

    def stmt(self, node: ast.AST, cls: str, fn: str) -> None:
        if isinstance(node, ast.Import):
            self.f.imports += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            self.f.imports += [mod, *[f"{mod}.{a.name}" for a in node.names]]
        elif isinstance(node, ast.ClassDef):
            self.cls_def(node)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            self.func_def(node, cls)
        else:
            self.collect_calls(node, fn)
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                    self.stmt(child, cls, fn)

    def cls_def(self, node: ast.ClassDef) -> None:
        c = Cls(node.name, node.lineno, node.end_lineno or node.lineno, "class",
                [_seg(self.text, b) for b in node.bases],
                [_attr_of(self.text, d) for d in node.decorator_list])
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                c.fields.append((_seg(self.text, item.annotation), item.target.id, item.lineno))
            elif isinstance(item, ast.Assign):
                for t in item.targets:
                    if isinstance(t, ast.Name) and t.id == "__tablename__" and isinstance(
                            item.value, ast.Constant) and isinstance(item.value.value, str):
                        c.aliases.append(item.value.value)
        self.f.classes.append(c)
        for item in node.body:
            if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                self.func_def(item, node.name)
            elif isinstance(item, ast.ClassDef):
                self.cls_def(item)
            else:
                self.collect_calls(item, "")

    def func_def(self, node: ast.FunctionDef | ast.AsyncFunctionDef, cls: str) -> None:
        a = node.args
        defaults = [None] * (len(a.args) - len(a.defaults)) + list(a.defaults)
        params = [Param(_seg(self.text, p.annotation), p.arg, _seg(self.text, d))
                  for p, d in zip(a.args, defaults, strict=True)]
        params += [Param(_seg(self.text, p.annotation), p.arg, _seg(self.text, d))
                   for p, d in zip(a.kwonlyargs, a.kw_defaults, strict=True)]
        body_line = node.body[0].lineno if node.body else node.lineno
        end = node.end_lineno or node.lineno
        fn = Func(node.name, node.lineno, end, cls,
                  [_attr_of(self.text, d) for d in node.decorator_list], params,
                  _seg(self.text, node.returns),
                  "\n".join(self.lines[body_line - 1:end]), body_line)
        self.f.funcs.append(fn)
        key = fn.qname
        for stmt in node.body:
            self.collect_calls(stmt, key)
        for stmt in node.body:  # nested defs (route functions inside an app factory)
            self.nested_stmt(stmt)

    def nested_stmt(self, stmt: ast.AST) -> None:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
            self.func_def(stmt, "")
        elif isinstance(stmt, ast.ClassDef):
            self.cls_def(stmt)
        else:
            self.nested(stmt)

    def nested(self, node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            self.nested_stmt(child)

    def collect_calls(self, node: ast.AST, fn: str) -> None:
        """Every call below ``node`` that is not inside a nested def (those own theirs)."""
        stack: list[tuple[ast.AST, str]] = [(node, "")]
        while stack:
            cur, assigned = stack.pop()
            if isinstance(cur, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            if isinstance(cur, ast.Assign) and isinstance(cur.value, ast.Call) and cur.targets \
                    and isinstance(cur.targets[0], ast.Name):
                stack.append((cur.value, cur.targets[0].id))
                for child in ast.iter_child_nodes(cur.value):
                    stack.append((child, ""))
                continue
            if isinstance(cur, ast.Call):
                func = cur.func
                if isinstance(func, ast.Attribute):
                    name, qual = func.attr, _seg(self.text, func.value)
                elif isinstance(func, ast.Name):
                    name, qual = func.id, ""
                else:
                    name, qual = "", ""
                if name:
                    self.f.calls.append(Call(name, qual, _args_text(self.text, cur), cur.lineno,
                                             fn, [], assigned))
            for child in ast.iter_child_nodes(cur):
                stack.append((child, ""))


def collect(text: str, path: str) -> FileFacts:
    """Facts of one Python file (raises ``SyntaxError`` on a file that does not parse)."""
    tree = ast.parse(text, filename=path)
    return _Collector(text, path).module(tree)
