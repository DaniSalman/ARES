"""The standard-library lexical extractor (the fallback for every language).

Used when tree-sitter (the pinned ``graph`` extra) is not installed, when a file fails to
parse, and for a Python file the ``ast`` module rejects. It tags class and function
definitions, route registrations, guard-like attributes and decorators and name-matched
calls with regular expressions over source whose comments and strings are masked; every graph
element built from its facts is ``lexical`` (:func:`conventions.build_part` with
``lexical=True``). It reads text; it never executes, imports or evaluates it.

It is deliberately less exact than a parser: the header of every graph result says which
extractor read each language, and how many files, so the answer is worth what it says.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ares.blue.tools.code_graph.facts import Attr, Call, Cls, FileFacts, Func, Param
from ares.blue.tools.code_graph.roles import split_args

MAX_ARGS_CHARS = 800
KEYWORDS = frozenset({
    "if", "for", "foreach", "while", "switch", "catch", "return", "new", "function", "def",
    "class", "using", "lock", "typeof", "nameof", "sizeof", "else", "elif", "except", "with",
    "when", "do", "try", "finally", "throw", "yield", "await", "async", "and", "or", "not",
    "in", "is", "as", "assert", "print", "fixed", "checked", "unchecked", "delegate", "base",
    "this", "super", "self", "match", "case", "default", "elseif", "array", "isset", "empty",
    "unset", "echo", "list", "exit", "die", "require", "include", "require_once",
    "include_once", "constructor", "get", "set", "init"})
CALL_KEYWORDS = KEYWORDS - {"get", "set", "init", "print", "base", "this", "super", "self"}


# --------------------------------------------------------------------------- #
# Masking: comments and strings become spaces (newlines and quote marks stay)
# --------------------------------------------------------------------------- #


def mask(text: str, lang: str) -> str:
    """``text`` with the inside of comments and string literals blanked, so braces and
    parentheses in them cannot confuse the scanners. Same length, same line breaks."""
    out = list(text)
    n = len(text)
    i = 0
    hash_comments = lang in ("python", "php")
    slash_comments = lang != "python"
    triple = lang == "python"
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if slash_comments and ch == "/" and nxt == "/" or hash_comments and ch == "#" and not (
                lang == "php" and nxt == "["):
            j = text.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif slash_comments and ch == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif ch in "\"'`":
            q = ch
            if triple and text.startswith(q * 3, i):
                end = text.find(q * 3, i + 3)
                end = n if end == -1 else end + 3
                for k in range(i + 3, max(i + 3, end - 3)):
                    if text[k] != "\n":
                        out[k] = " "
                i = end
                continue
            j = i + 1
            while j < n and text[j] != q:
                if text[j] == "\\" and j + 1 < n:
                    j += 1
                elif text[j] == "\n" and q != "`":
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                if text[k] != "\n":
                    out[k] = " "
            i = j + 1
        else:
            i += 1
    return "".join(out)


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    return starts


def _line_of(starts: list[int], offset: int) -> int:
    lo, hi = 0, len(starts)
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if starts[mid] <= offset:
            lo = mid
        else:
            hi = mid
    return lo + 1


def _balanced(text: str, open_at: int, opener: str = "(", closer: str = ")") -> int:
    """Index of the bracket closing the one at ``open_at`` (strings respected), or -1."""
    depth, quote, i, n = 0, "", open_at, len(text)
    while i < n:
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


# --------------------------------------------------------------------------- #
# Attributes, parameters, bases
# --------------------------------------------------------------------------- #

_ATTR_ITEM = re.compile(r"^\s*([\w.\\]+)\s*(?:\((.*)\))?\s*$", re.DOTALL)


def parse_attr_items(inner: str, line: int) -> list[Attr]:
    """``Authorize(Roles = "A"), Route("x")`` -> attributes."""
    out: list[Attr] = []
    for item in split_args(inner):
        m = _ATTR_ITEM.match(item)
        if m:
            out.append(Attr(m.group(1), (m.group(2) or "").strip(), line))
    return out


def parse_params(lang: str, text: str) -> list[Param]:
    out: list[Param] = []
    for raw in split_args(text):
        raw = raw.strip()
        if not raw:
            continue
        attrs: list[Attr] = []
        while True:  # leading [FromBody] / @RequestBody(...) / @Body()
            m = re.match(r"^\[([^\]]*)\]\s*", raw) if lang == "csharp" else re.match(
                r"^@(\w+)(?:\(([^)]*)\))?\s*", raw)
            if not m:
                break
            attrs += parse_attr_items(m.group(1), 0) if lang == "csharp" else [
                Attr(m.group(1), m.group(2) or "", 0)]
            raw = raw[m.end():]
        default = ""
        if "=" in raw and lang != "typescript":
            raw, _, default = raw.partition("=")
        typ, name = "", ""
        if lang in ("typescript", "javascript"):
            core = re.sub(r"^(?:public|private|protected|readonly|override)\s+", "", raw.strip())
            core = re.sub(r"^(?:public|private|protected|readonly|override)\s+", "", core)
            core, _, default = core.partition("=")
            name, _, typ = core.partition(":")
            name = name.strip().lstrip(".").rstrip("?")
        elif lang == "php":
            m2 = re.match(r"^(?:(?:public|private|protected|readonly)\s+)*(.*?)\s*&?\.{0,3}"
                          r"\$(\w+)", raw)
            typ, name = (m2.group(1), m2.group(2)) if m2 else ("", raw.strip())
        elif lang == "python":
            name, _, typ = raw.partition(":")
            name = name.strip().lstrip("*")
        else:  # csharp, java
            raw = re.sub(r"\b(?:this|ref|out|in|params|final)\s+", "", raw)
            m3 = re.match(r"^(.*\S)\s+(\w+)\s*$", raw.strip())
            typ, name = (m3.group(1), m3.group(2)) if m3 else ("", raw.strip())
        out.append(Param(typ.strip(), name.strip(), default.strip(), attrs))
    return out


def _bases(lang: str, header: str) -> list[str]:
    """Base classes and interfaces from a class header (text after the class name)."""
    header = re.sub(r"\bwhere\b.*", "", header, flags=re.DOTALL)
    bases: list[str] = []
    if lang == "csharp":
        m = re.search(r":\s*(.+)$", header.strip(), re.DOTALL)
        if m:
            bases = split_args(m.group(1))
    elif lang == "java":
        for kw in ("extends", "implements"):
            m = re.search(rf"\b{kw}\s+(.+?)(?=\bimplements\b|\bextends\b|\bpermits\b|$)", header,
                          re.DOTALL)
            if m:
                bases += split_args(m.group(1))
    elif lang in ("typescript", "javascript"):
        for kw in ("extends", "implements"):
            m = re.search(rf"\b{kw}\s+(.+?)(?=\bimplements\b|\bextends\b|$)", header,
                          re.DOTALL)
            if m:
                bases += split_args(m.group(1))
    elif lang == "php":
        for kw in ("extends", "implements"):
            m = re.search(rf"\b{kw}\s+(.+?)(?=\bimplements\b|\bextends\b|$)", header,
                          re.DOTALL)
            if m:
                bases += [b.rsplit("\\", 1)[-1] for b in split_args(m.group(1))]
    return [b.strip() for b in bases if b.strip()]


# --------------------------------------------------------------------------- #
# Calls
# --------------------------------------------------------------------------- #

_CALL = re.compile(
    r"((?:[\w$]+(?:\?\.|\.|::|->))*)([A-Za-z_$][\w$]*)\s*(?:<([^<>()]*)>)?\s*\(")
_CHAIN = re.compile(r"\s*(?:\?\.|\.|->)\s*([A-Za-z_]\w*)\s*(?:<[^<>()]*>)?\s*\(")
_ASSIGNED = re.compile(r"(?:^|[\s;{(,])(?:(?:var|let|const|final|auto|val)\s+|[\w<>\[\],.?]+\s+)?"
                       r"\$?([A-Za-z_]\w*)\s*=\s*(?:await\s+)?(?:new\s+)?$")
_INLINE = re.compile(r"=>|\bfunction\b|\bdelegate\b|\blambda\b")


def _calls(lang: str, text: str, masked: str, starts: list[int], skip: list[tuple[int, int]],
           owner_of: Callable[[int], str]
           ) -> tuple[list[Call], list[tuple[int, int, int]], list[int]]:
    """Name-matched calls in ``masked`` (offsets inside ``skip`` spans are declarations).
    Also the top-level inline function literals found among call arguments (start line, start
    offset, end offset) and the start offset of every call."""
    calls: list[Call] = []
    offsets: list[int] = []
    inlines: list[tuple[int, int, int]] = []
    pos = 0
    n = len(masked)
    skip_sorted = sorted(skip)
    while pos < n:
        m = _CALL.search(masked, pos)
        if not m:
            break
        pos = m.start(2) + 1  # continue just after the name: nested calls stay visible
        name = m.group(2)
        if name in CALL_KEYWORDS:
            continue
        start = m.start(1) if m.group(1) else m.start(2)
        if any(a <= start < b for a, b in skip_sorted):
            continue
        open_at = m.end() - 1
        close = _balanced(masked, open_at)
        if close == -1:
            continue
        args_raw = text[open_at + 1:close]
        line = _line_of(starts, m.start(2))
        qual = m.group(1)
        qual = re.sub(r"(?:\?\.|\.|::|->)$", "", qual) if qual else ""
        # chained calls on the result: .RequireAuthorization(), ->middleware('auth')
        chain: list[tuple[str, str]] = []
        cur = close + 1
        while True:
            cm = _CHAIN.match(masked, cur)
            if not cm:
                break
            c_open = cm.end() - 1
            c_close = _balanced(masked, c_open)
            if c_close == -1:
                break
            chain.append((cm.group(1), text[c_open + 1:c_close][:MAX_ARGS_CHARS]))
            cur = c_close + 1
        prefix = masked[max(0, starts[line - 1]):start]
        am = _ASSIGNED.search(prefix.strip() + " ") if prefix.strip() else None
        inline_lines: list[int] = []
        arg_text = masked[open_at + 1:close]
        for im in _INLINE.finditer(arg_text):
            before = arg_text[:im.start()]
            depth = (before.count("(") - before.count(")") + before.count("{")
                     - before.count("}") + before.count("[") - before.count("]"))
            if depth != 0 and not (im.group(0) == "=>" and depth == 0):
                continue
            at = open_at + 1 + im.start()
            if _line_of(starts, at) in inline_lines:
                continue
            inline_lines.append(_line_of(starts, at))
            inlines.append((_line_of(starts, at), at, close))
        offsets.append(start)
        calls.append(Call(name, qual, args_raw[:MAX_ARGS_CHARS], line, owner_of(start), chain,
                          am.group(1) if am else "", sorted(inline_lines),
                          (m.group(3) or "").strip()))
    return calls, inlines, offsets


# --------------------------------------------------------------------------- #
# Brace languages (C#, Java, TypeScript/JavaScript, PHP)
# --------------------------------------------------------------------------- #

_MODS = (r"(?:(?:public|private|protected|internal|static|virtual|override|async|abstract|sealed|"
         r"new|extern|partial|readonly|final|synchronized|default|export|declare|unsafe|"
         r"required|native|transient|volatile)\s+)*")
_CLASS_RX: dict[str, re.Pattern[str]] = {
    "csharp": re.compile(rf"^\s*{_MODS}(?:record\s+)?(class|interface|struct|record|enum)\s+"
                         r"(\w+)(?:<[^>{]*>)?(?:\s*\([^)]*\))?([^{;]*)"),
    "java": re.compile(rf"^\s*{_MODS}(class|interface|enum|record|@interface)\s+(\w+)"
                       r"(?:<[^>{]*>)?(?:\s*\([^)]*\))?([^{;]*)"),
    "typescript": re.compile(rf"^\s*{_MODS}(?:default\s+)?(?:abstract\s+)?(class|interface)\s+"
                             r"(\w+)(?:<[^>{]*>)?([^{;]*)"),
    "php": re.compile(r"^\s*(?:(?:abstract|final|readonly)\s+)*(class|interface|trait)\s+(\w+)"
                      r"([^{;]*)"),
}
_METHOD_RX: dict[str, re.Pattern[str]] = {
    "csharp": re.compile(rf"^\s*{_MODS}(?:[\w<>\[\]?,.()\s]+?\s+)?(\w+)\s*(?:<[^>()]*>)?\s*\("),
    "java": re.compile(rf"^\s*{_MODS}(?:<[^>]+>\s+)?(?:[\w<>\[\]?,.\s]+?\s+)?(\w+)\s*\("),
    "typescript": re.compile(rf"^\s*{_MODS}(?:get\s+|set\s+)?(\*?\s*\w+)\s*(?:<[^>()]*>)?\s*\("),
    "php": re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*function"
                      r"\s+&?(\w+)\s*\("),
}
_TS_FUNC = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*(?:<[^>()]*>)?\s*\(")
_TS_ARROW = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s+)?"
    r"(?:\([^)]*\)|\w+)\s*(?::\s*[^=>{]+)?=>")
_FIELD_RX: dict[str, re.Pattern[str]] = {
    "csharp": re.compile(r"^\s*(?:(?:public|private|protected|internal|static|readonly|virtual|"
                         r"required|new|override)\s+)+([\w<>\[\]?,.\s]+?)\s+(_?\w+)\s*"
                         r"(?:=[^;(]*;|;|\{\s*get\b)"),
    "java": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:private|protected|public|static|"
                       r"final|volatile|transient)\s+)+([\w<>\[\]?,.\s]+?)\s+(\w+)\s*(?:=[^;]*)?;"),
    "typescript": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:private|protected|public|"
                             r"static|readonly)\s+)+(\w+)\s*[?!]?\s*:\s*([^=;]+)"),
    "php": re.compile(r"^\s*(?:(?:private|protected|public|static|readonly)\s+)+"
                      r"(?:([\w\\?|]+)\s+)?\$(\w+)"),
}
_CONTROL = frozenset({"if", "for", "foreach", "while", "switch", "catch", "return", "using",
                      "lock", "else", "do", "try", "finally", "when", "new", "throw", "await",
                      "fixed", "checked", "elseif", "match", "function", "delegate"})
_ATTR_LINE: dict[str, re.Pattern[str]] = {
    "csharp": re.compile(r"^\s*(\[.*\])\s*$"),
    "java": re.compile(r"^\s*(@\w[\w.]*(?:\(.*)?)\s*$"),
    "typescript": re.compile(r"^\s*(@\w[\w.]*(?:\(.*)?)\s*$"),
    "php": re.compile(r"^\s*(#\[.*\])\s*$"),
}


def _attrs_from_line(lang: str, text: str, line: int) -> list[Attr]:
    text = text.strip()
    if lang == "csharp":
        out: list[Attr] = []
        for m in re.finditer(r"\[([^\[\]]*(?:\([^)]*\)[^\[\]]*)*)\]", text):
            out += parse_attr_items(m.group(1), line)
        return out
    if lang == "php":
        pm = re.match(r"#\[(.*)\]\s*$", text)
        return parse_attr_items(pm.group(1), line) if pm else []
    m2 = re.match(r"@([\w.]+)\s*(?:\((.*)\))?\s*$", text, re.DOTALL)
    return [Attr(m2.group(1), (m2.group(2) or "").strip(), line)] if m2 else []


def collect_brace(lang: str, text: str, path: str) -> FileFacts:
    """Facts of a C#, Java, TypeScript/JavaScript or PHP file."""
    lg = "typescript" if lang == "javascript" else lang
    facts = FileFacts(path, lang, text=text)
    masked = mask(text, lang)
    starts = _line_starts(text)
    lines = text.splitlines()
    mlines = masked.splitlines()
    n = len(lines)
    class_rx, method_rx = _CLASS_RX[lg], _METHOD_RX[lg]
    skip: list[tuple[int, int]] = []  # declaration and attribute spans: not calls
    class_ranges: list[tuple[int, int, str]] = []  # (start line, end line, class name)
    func_ranges: list[tuple[int, int, str]] = []  # (start line, end line, qname)
    pending: list[Attr] = []
    pending_start = -1

    def block_end(from_line: int) -> tuple[int, int]:
        """(line of the opening brace, line of its closing brace) at/after ``from_line``,
        ``(-1, -1)`` when the declaration has no block before a ';'."""
        off = starts[from_line - 1]
        i, depth, opened, open_line = off, 0, False, -1
        while i < len(masked):
            ch = masked[i]
            if ch == ";" and not opened:
                return -1, -1
            if ch == "{":
                if not opened:
                    open_line = _line_of(starts, i)
                opened = True
                depth += 1
            elif ch == "}" and opened:
                depth -= 1
                if depth == 0:
                    return open_line, _line_of(starts, i)
            i += 1
        return (open_line, n) if opened else (-1, -1)

    def class_at(line: int) -> str:
        best, best_span = "", 10**9
        for a, b, name in class_ranges:
            if a < line <= b and b - a < best_span:
                best, best_span = name, b - a
        return best

    i = 0
    while i < n:
        raw, ml = lines[i], mlines[i] if i < len(mlines) else ""
        ln = i + 1
        if not ml.strip():
            i += 1
            continue
        am = _ATTR_LINE[lg].match(raw)
        if am and (lg != "csharp" or not re.match(r"^\s*\[\s*\]", raw)):
            attr_text, j = raw, i
            if lg != "csharp" and attr_text.count("(") > attr_text.count(")"):
                while j + 1 < n and attr_text.count("(") > attr_text.count(")"):
                    j += 1
                    attr_text += " " + lines[j].strip()
            if pending_start < 0:
                pending_start = ln
            pending += _attrs_from_line(lg, attr_text, ln)
            skip.append((starts[i], starts[min(j + 1, n - 1)] if j + 1 < n else len(text)))
            i = j + 1
            continue
        header = ml
        if lg == "typescript":
            # inline decorators: `@Get(':id') async update(...)` on one line
            while True:
                im = re.match(r"^\s*@([\w.]+)\s*(?:\(((?:[^()]|\([^()]*\))*)\))?\s*", header)
                if not im:
                    break
                pending.append(Attr(im.group(1), (im.group(2) or "").strip(), ln))
                skip.append((starts[i], starts[i] + im.end()))
                header = " " * im.end() + header[im.end():]
                raw = " " * im.end() + raw[im.end():]
        cm = class_rx.match(header)
        if cm and cm.group(1) != "enum" or (cm and lg in ("csharp", "java")):
            kind, name, tail = cm.group(1), cm.group(2), cm.group(3)
            # a class header can continue on the next lines until its '{'
            k = i
            rest = header[cm.end(3):]
            while "{" not in rest and ";" not in rest and k + 1 < n and k - i < 6:
                k += 1
                tail += " " + mlines[k].split("{", 1)[0]
                rest = mlines[k]
            _o, end = block_end(ln)
            end = end if end != -1 else ln
            cls = Cls(name, ln, end, "class" if kind == "@interface" else kind,
                      _bases(lg, tail), pending[:])
            if lg == "csharp" and kind == "record":
                pm = re.search(rf"\brecord\s+{name}\s*(?:<[^>]*>)?\s*\(([^)]*)\)", raw)
                if pm:
                    for p in parse_params(lg, pm.group(1)):
                        cls.fields.append((p.type, p.name, ln))
            facts.classes.append(cls)
            class_ranges.append((ln, end, name))
            skip.append((starts[i], starts[min(k + 1, n - 1)] if k + 1 < n else len(text)))
            pending, pending_start = [], -1
            i += 1
            continue
        fm = None
        fname = ""
        if lg == "typescript":
            fm = _TS_FUNC.match(header)
            if not fm and not class_at(ln):
                fm = _TS_ARROW.match(header)
        cur_cls = class_at(ln)
        if fm is None and (cur_cls or lg == "php") and not ml.lstrip().startswith(
                ("return", "new ", "throw", "else", "}")):
            fm = method_rx.match(header)
        if fm is not None:
            fname = fm.group(1).strip().lstrip("*").strip()
        if fm is not None and fname and fname not in _CONTROL and not (
                lg == "typescript" and ml.rstrip().endswith(";") and "{" not in ml
                and "=>" not in ml and cur_cls and "(" in ml and ml.count("(") == ml.count(")")
                and not re.search(r"\)\s*(?::\s*[^;{]+)?\s*[{;]\s*$", ml)):
            # signature may span several lines; find the matching ')' from the first '('
            sig_off = starts[i] + header.index("(", fm.end(1) - 1) if "(" in header[
                fm.end(1) - 1:] else starts[i]
            close = _balanced(masked, header.index("(", fm.end(1) - 1) + starts[i]) \
                if "(" in header[fm.end(1) - 1:] else -1
            if close == -1:
                i += 1
                continue
            params_text = text[sig_off + 1:close]
            sig_end_line = _line_of(starts, close)
            tail_off = close + 1
            tail_end = masked.find("{", tail_off)
            semi = masked.find(";", tail_off)
            expr_body = re.match(r"\s*(?::[^{;=]*)?=>", masked[tail_off:tail_off + 600]) \
                if lg in ("csharp", "typescript") else None
            ret = ""
            if lg in ("csharp", "java"):
                pre = raw[:fm.start(1)] if fm else ""
                ret = re.sub(rf"^\s*{_MODS}", "", pre).strip()
                ret = re.sub(r"^<[^>]+>\s*", "", ret)
            elif lg == "typescript":
                rm = re.match(r"\s*:\s*([^{=;]+?)\s*(?:\{|=>|;|$)", masked[tail_off:tail_off + 300])
                ret = rm.group(1).strip() if rm else ""
            elif lg == "php":
                rm = re.match(r"\s*:\s*([\w\\?|]+)", masked[tail_off:tail_off + 100])
                ret = rm.group(1) if rm else ""
            if expr_body or (semi != -1 and (tail_end == -1 or semi < tail_end)
                             and not re.match(r"\s*[{]", masked[tail_off:tail_off + 3])):
                body_start_line = sig_end_line
                end_line = _line_of(starts, semi if semi != -1 else close)
                if expr_body and semi != -1:
                    end_line = _line_of(starts, semi)
            else:
                _o, end_line = block_end(sig_end_line)
                body_start_line = _o if _o != -1 else sig_end_line
                end_line = end_line if end_line != -1 else sig_end_line
            ctor = bool(cur_cls) and fname in (cur_cls, "constructor", "__construct")
            fn = Func(fname, pending_start if 0 < pending_start < ln else ln, end_line,
                      cur_cls, pending[:], parse_params(lg, params_text), ret.strip(),
                      "\n".join(lines[body_start_line:end_line]) if end_line > body_start_line
                      else "", body_start_line + 1)
            fn.line = ln
            facts.funcs.append(fn)
            func_ranges.append((ln, end_line, fn.qname))
            if ctor and facts.classes:  # injected dependencies are fields of the class
                for p in fn.params:
                    for c in facts.classes:
                        if c.name == cur_cls and p.name:
                            c.fields.append((p.type, p.name, ln))
            skip.append((starts[i], close + 1))
            pending, pending_start = [], -1
            i = i + 1
            continue
        if cur_cls:
            fieldm = _FIELD_RX[lg].match(raw)
            if fieldm and "(" not in raw.split("=")[0]:
                typ, nm = fieldm.group(1), fieldm.group(2)
                if lg == "typescript":
                    typ, nm = nm, typ
                for c in facts.classes:
                    if c.name == cur_cls:
                        c.fields.append(((typ or '').strip(), (nm or '').strip(), ln))
        if not ml.strip().startswith(("@", "[", "#[")):
            pending, pending_start = [], -1
        i += 1

    def owner_of(offset: int) -> str:
        line = _line_of(starts, offset)
        best, span = "", 10**9
        for a, b, q in func_ranges:
            if a <= line <= b and b - a < span:
                best, span = q, b - a
        return best

    facts.calls, inlines, offsets = _calls(lg, text, masked, starts, skip, owner_of)
    _anon_funcs(facts, inlines, offsets, text, starts)
    return facts


def _anon_funcs(facts: FileFacts, inlines: list[tuple[int, int, int]], offsets: list[int],
                text: str, starts: list[int]) -> None:
    """A function literal passed to a call (``app.get('/x', (req, res) => ...)``) is an
    anonymous function of its own; the calls inside it belong to it."""
    seen: set[int] = set()
    for line, at, close in inlines:
        if line in seen:
            continue
        seen.add(line)
        end = _line_of(starts, close)
        facts.funcs.append(Func("<anon>", line, end, "", body=text[at:close], body_line=line,
                                anon=True))
        for call, off in zip(facts.calls, offsets, strict=True):
            if at < off < close and not call.fn:
                call.fn = f"{facts.path}:anon@{line}"


# --------------------------------------------------------------------------- #
# Python (indentation based; used when ast rejects a file)
# --------------------------------------------------------------------------- #

_PY_CLASS = re.compile(r"^(\s*)class\s+(\w+)\s*(?:\(([^)]*)\))?\s*:")
_PY_DEF = re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\(")
_PY_DEC = re.compile(r"^\s*@([\w.]+)\s*(?:\((.*))?$")


def collect_python(text: str, path: str) -> FileFacts:
    facts = FileFacts(path, "python", text=text)
    masked = mask(text, "python")
    starts = _line_starts(text)
    lines, mlines = text.splitlines(), masked.splitlines()
    n = len(lines)
    pending: list[Attr] = []
    skip: list[tuple[int, int]] = []
    ranges: list[tuple[int, int, str]] = []
    class_stack: list[tuple[int, str]] = []  # (indent, name)

    def indent(s: str) -> int:
        return len(s) - len(s.lstrip())

    def block_end(i: int, ind: int) -> int:
        j = i + 1
        last = i + 1
        while j < n:
            if mlines[j].strip():
                if indent(mlines[j]) <= ind:
                    break
                last = j + 1
            j += 1
        return last

    for i in range(n):
        ml = mlines[i]
        if not ml.strip():
            continue
        ind = indent(ml)
        while class_stack and ind <= class_stack[-1][0]:
            class_stack.pop()
        imp = re.match(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", ml)
        if imp:
            facts.imports.append(imp.group(1) or imp.group(2).strip())
        dm = _PY_DEC.match(lines[i])
        if dm and ml.lstrip().startswith("@"):
            args, j = dm.group(2) or "", i
            if dm.group(2) is not None:
                full = lines[i][lines[i].index("(") + 1:]
                depth = full.count("(") - full.count(")") + 1
                while depth > 0 and j + 1 < n:
                    j += 1
                    full += " " + lines[j].strip()
                    depth += lines[j].count("(") - lines[j].count(")")
                args = full.rsplit(")", 1)[0]
            pending.append(Attr(dm.group(1), args.strip(), i + 1))
            skip.append((starts[i], starts[min(j + 1, n - 1)]))
            continue
        cm = _PY_CLASS.match(ml)
        if cm:
            end = block_end(i, ind)
            cls = Cls(cm.group(2), i + 1, end, "class",
                      [b.strip() for b in split_args(cm.group(3) or "")], pending[:])
            for k in range(i + 1, end):
                fm = re.match(rf"^\s{{{ind + 1},}}(\w+)\s*:\s*([^=]+?)\s*(?:=.*)?$", mlines[k])
                if fm and indent(mlines[k]) == indent(mlines[i + 1] if i + 1 < n else "x"):
                    cls.fields.append((fm.group(2), fm.group(1), k + 1))
                tm = re.match(r"^\s+__tablename__\s*=\s*['\"](\w+)", lines[k])
                if tm:
                    cls.aliases.append(tm.group(1))
            facts.classes.append(cls)
            class_stack.append((ind, cm.group(2)))
            pending = []
            continue
        fm = _PY_DEF.match(ml)
        if fm:
            j, depth = i, 0
            sig = ""
            while j < n:
                sig += " " + mlines[j].strip()
                depth = sig.count("(") - sig.count(")")
                if depth <= 0 and mlines[j].rstrip().endswith(":"):
                    break
                j += 1
                if j - i > 12:
                    break
            pm = re.search(r"\((.*)\)\s*(?:->\s*([^:]+))?\s*:\s*$", sig, re.DOTALL)
            raw_sig = " ".join(lines[i:j + 1])
            pm2 = re.search(r"\((.*)\)\s*(?:->\s*([^:]+))?\s*:", raw_sig, re.DOTALL)
            params_text = pm2.group(1) if pm2 else (pm.group(1) if pm else "")
            ret = (pm2.group(2) if pm2 and pm2.group(2) else "").strip()
            end = block_end(j, ind)
            cls_name = class_stack[-1][1] if class_stack and class_stack[-1][0] < ind else ""
            fn = Func(fm.group(2), i + 1, end, cls_name, pending[:],
                      parse_params("python", params_text), ret,
                      "\n".join(lines[j + 1:end]), j + 2)
            facts.funcs.append(fn)
            ranges.append((i + 1, end, fn.qname))
            skip.append((starts[i], starts[min(j + 1, n - 1)]))
            pending = []
            continue
        pending = []

    def owner_of(offset: int) -> str:
        line = _line_of(starts, offset)
        best, span = "", 10**9
        for a, b, q in ranges:
            if a <= line <= b and b - a < span:
                best, span = q, b - a
        return best

    facts.calls, _inl, _off = _calls("python", text, masked, starts, skip, owner_of)
    return facts


def collect(lang: str, text: str, path: str) -> FileFacts:
    """Facts of one file by regular expressions (any indexed language)."""
    if lang == "python":
        return collect_python(text, path)
    return collect_brace(lang, text, path)
