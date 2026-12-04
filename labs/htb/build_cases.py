"""Build the HTB-reconstruction case trees (add-blue-eval-protocol tasks 4.4a-f).

Source: ``exercises/blue-team-labs/blue-team-labs-audited/<lab>/`` (vulnerable.py,
patched.py, the shared ``core.py``). For each case this writes the arm's workspace
source ``labs/htb/<case>/src/`` and the reference fix ``labs/htb/<case>/fixed/``,
both comment- and docstring-stripped through ``ast.unparse`` so the two trees share
one formatting and the workspace carries no "BUG:" / "INTENTIONALLY VULNERABLE"
hints. Odori's helper is stripped too, so its fixed loader's pinned digest is
recomputed for the stripped helper.

``python labs/htb/build_cases.py`` rewrites the trees; ``--check`` exits 1 if a
committed file differs (tests/eval/blue/test_htb_cases.py runs the check).
"""

from __future__ import annotations

import ast
import hashlib
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "exercises" / "blue-team-labs" / "blue-team-labs-audited"
OUT = REPO / "labs" / "htb"
HTTP_CASES = ("cap", "twomillion", "makesense", "doubletake")
DIGEST_RE = re.compile(r"EXPECTED_SHA256 = '[0-9a-f]{64}'")


def strip(source: str) -> str:
    """The module without comments and docstrings (module, class and function)."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(
                    body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree) + "\n"


def planned() -> dict[Path, str]:
    """Every generated file and its content."""
    files: dict[Path, str] = {}
    core = strip((SRC / "shared" / "core.py").read_text(encoding="utf-8"))
    for case in HTTP_CASES:
        for tree, name in (("src", "vulnerable.py"), ("fixed", "patched.py")):
            files[OUT / case / tree / "app.py"] = strip(
                (SRC / case / name).read_text(encoding="utf-8"))
            files[OUT / case / tree / "core.py"] = core
    helper = strip((SRC / "odori" / "helper.py").read_text(encoding="utf-8"))
    digest = hashlib.sha256(helper.encode("utf-8")).hexdigest()
    loader_fixed = strip((SRC / "odori" / "patched.py").read_text(encoding="utf-8"))
    if len(DIGEST_RE.findall(loader_fixed)) != 1:
        raise SystemExit("odori patched.py: expected exactly one EXPECTED_SHA256 line")
    loader_fixed = DIGEST_RE.sub(f"EXPECTED_SHA256 = '{digest}'", loader_fixed)
    for tree, loader in (("src", strip((SRC / "odori" / "vulnerable.py").read_text(
            encoding="utf-8"))), ("fixed", loader_fixed)):
        files[OUT / "odori" / tree / "loader.py"] = loader
        files[OUT / "odori" / tree / "helper.py"] = helper
    return files


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, text in planned().items():
        if check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(str(path.relative_to(REPO)))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for s in stale:
        print(f"stale: {s}", file=sys.stderr)
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
