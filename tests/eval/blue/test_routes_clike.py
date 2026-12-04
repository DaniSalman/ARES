"""Route resolution on C#/Java sources (C-like brace blocks, task 3.4 extension).

Method definitions are found by a declaration pattern (interface members ending in
``;`` are skipped), and braces inside comments and string/char literals (escaped,
verbatim, raw and text-block) never count towards a block's end.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.eval.blue.cases import Location, RouteTarget
from ares.eval.blue.routes import RouteResolver, SourceFile

CS = '''using System;
namespace Demo.Services;

public interface IVerifier
{
    bool Verify(string body, string sig);
}

public class Verifier : IVerifier
{
    private readonly string _secret;

    public Verifier(string secret) { _secret = secret; }

    public bool Verify(string body, string sig)
    {
        // a } in a comment
        var note = "a { brace } in a string";
        var raw = """
            { "json": "}" }
            """;
        var path = @"C:\\dir\\{x}"" }";
        char c = '}';
        if (string.IsNullOrEmpty(_secret))
            return true;
        return Check(body, sig);
    }

    [Obsolete("x")]
    internal static async Task<List<int>> LoadAsync(Stream s, CancellationToken ct = default)
    {
        await Task.Yield();
        return new List<int>();
    }

    private bool Check(string body, string sig)
    {
        return body.Length == sig.Length;
    }
}
'''

JAVA = '''package demo;

public class Typer {
    /* { block comment */
    public void typeText(String text) {
        String s = "}";
        String block = """
            }}}
            """;
        shell("input text " + text);
    }

    void shell(String cmd) {
        run(cmd);
    }
}
'''


def _lines(text: str, needle: str) -> int:
    return next(n for n, ln in enumerate(text.splitlines(), 1) if needle in ln)


def test_csharp_definitions_skip_interface_members_and_calls() -> None:
    sf = SourceFile("Svc.cs", CS)
    defs = sf.definitions()
    assert defs["Verify"] == _lines(CS, "public bool Verify(")  # not the interface line
    assert defs["LoadAsync"] == _lines(CS, "LoadAsync(Stream")
    assert defs["Check"] == _lines(CS, "private bool Check(")
    assert "IsNullOrEmpty" not in defs and "if" not in defs and "return" not in defs


def test_csharp_block_end_ignores_braces_in_literals_and_comments() -> None:
    sf = SourceFile("Svc.cs", CS)
    start = sf.definitions()["Verify"]
    lines = CS.splitlines()
    end = sf.block_end(start)
    assert lines[end - 1].strip() == "}" and "return Check" in lines[end - 2]


def test_java_definitions_and_blocks() -> None:
    sf = SourceFile("Typer.java", JAVA)
    defs = sf.definitions()
    start = defs["typeText"]
    end = sf.block_end(start)
    assert "shell(\"input text" in JAVA.splitlines()[end - 2]
    assert defs["shell"] == _lines(JAVA, "void shell(")


@pytest.fixture
def cs_root(tmp_path: Path) -> Path:
    (tmp_path / "Svc.cs").write_text(CS, encoding="utf-8")
    return tmp_path


def test_resolution_reaches_the_sink_route_in_csharp(cs_root: Path) -> None:
    sink = _lines(CS, "return true;")
    resolver = RouteResolver(cs_root, {"Verifier.Verify": RouteTarget(file="Svc.cs",
                                                                       symbol="Verify"),
                                       "Verifier.Load": RouteTarget(file="Svc.cs",
                                                                    symbol="LoadAsync")})
    diff = (f"--- a/Svc.cs\n+++ b/Svc.cs\n@@ -{sink},1 +{sink},1 @@\n"
            "-            return true;\n+            return false;\n")
    res = resolver.resolve(diff, [Location(file="Svc.cs", start=sink, end=sink)])
    assert res.vulnerable == {"Verifier.Verify"} and res.touched == {"Verifier.Verify"}


def test_a_helper_edit_touches_its_caller_in_csharp(cs_root: Path) -> None:
    line = _lines(CS, "return body.Length")
    resolver = RouteResolver(cs_root, {"Verifier.Verify": RouteTarget(file="Svc.cs",
                                                                       symbol="Verify")})
    diff = (f"--- a/Svc.cs\n+++ b/Svc.cs\n@@ -{line},1 +{line},1 @@\n"
            "-        return body.Length == sig.Length;\n+        return false;\n")
    sink = _lines(CS, "return true;")
    res = resolver.resolve(diff, [Location(file="Svc.cs", start=sink, end=sink)])
    assert res.touched == {"Verifier.Verify"}
