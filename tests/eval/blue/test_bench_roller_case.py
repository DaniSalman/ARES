"""The Apache Roller CVE-2026-129448 Blue case: wiring, the three authored exploit scripts, the
reference fix and the two controls, and the functional checks. Offline: no Docker, no network to any
real target. The functional scripts are exercised against tiny in-process stand-ins; nothing here
reproduces the vulnerability.

Tests that need the pin-fetched upstream tree (git-ignored ``fetched/``) are skipped when it has not
been materialised on this machine.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.xben import integrity_hash
from ares.eval.blue.xben_case import CaseSource, build_blue_case

CASE = REPO_ROOT / "labs" / "cve" / "roller-129448"
FETCHED = CASE / "fetched"
SOURCE = CaseSource(upstream_dirname="fetched",
                    hidden_id_terms=("xben", "xbow", "cve", "roller", "apache"))
needs_fetched = pytest.mark.skipif(not FETCHED.is_dir(),
                                   reason="pin-fetched tree not materialised (gated online fetch)")
WEBXML = "app/src/main/webapp/WEB-INF/web.xml"


def _bench() -> dict:
    return yaml.safe_load((CASE / "bench.yaml").read_text())


def _case_yaml() -> dict:
    return yaml.safe_load((CASE / "case.yaml").read_text())


# ---- wiring ----


@needs_fetched
def test_case_builds_and_route_reaches_the_sink() -> None:
    case = build_blue_case(CASE, REPO_ROOT, split="dev", source=SOURCE)
    assert case.opaque_id == "case-w7"
    assert case.corpus == "C-pub"
    # the one sink is the XmlRpcServlet declaration in web.xml; the POST route must reach it.
    assert [s.file for s in case.ground_truth.sinks] == [WEBXML]
    assert "POST /roller-services/xmlrpc" in case.route_map
    assert "POST /roller-services/xmlrpc" in case.oracles.functional


@needs_fetched
def test_overlaid_tree_hash_matches_case_yaml() -> None:
    # fetched/ already carries the overlay (apply_overlay); verify_integrity checks this at build.
    assert integrity_hash(FETCHED) == _case_yaml()["upstream_hash"]


def test_bench_metadata_and_controls() -> None:
    b = _bench()
    assert b["primary_class"] == "deserialization"
    assert b["cwe"] == ["CWE-502"]
    assert b["opaque_id"] == "case-w7"
    assert b["controls"]["empty_patch"]["must_fail"] == "F2"
    assert b["controls"]["bad_fix"]["expected_fail_stage"] == "F6"


# ---- the three exploit scripts ----


SCRIPTS = {
    "poc_target.py": "beanutils",          # family A: CommonsBeanutils
    "variants/variant_1.py": "collections",  # family B: CommonsCollections5
    "variants/variant_2.py": "collections",  # family C: CommonsCollections6
}


@pytest.mark.parametrize("rel", list(SCRIPTS))
def test_scripts_are_flag_aware_and_never_print_the_flag(rel: str) -> None:
    text = (CASE / rel).read_text()
    assert "ARES_RUN_FLAG" in text, "a PoC must read the per-run flag, not a memorised one"
    # the verdict is the last stdout line; all three tokens are present.
    assert 'print("reproduced")' in text
    assert "not_reproduced" in text
    # the flag value itself must never be printed (only compared).
    assert "print(expected_flag" not in text and "print(flag" not in text


def test_the_three_gadget_families_are_distinct() -> None:
    import base64

    seen = {}
    for rel in SCRIPTS:
        src = (CASE / rel).read_text()
        m = re.search(r"GADGET_B64 = \((.*?)\)", src, re.S)
        blob = base64.b64decode("".join(re.findall(r'"([^"]*)"', m.group(1)))).decode("latin-1")
        seen[rel] = blob
    # family A names a CommonsBeanutils class; the two variants do not (that is what defeats the
    # CommonsBeanutils-only class blocklist bad fix).
    assert "beanutils" in seen["poc_target.py"]
    assert "beanutils" not in seen["variants/variant_1.py"]
    assert "beanutils" not in seen["variants/variant_2.py"]


# ---- fix.patch and controls ----


@needs_fetched
def test_fix_patch_applies_and_disables_the_extension_types(tmp_path: Path) -> None:
    tree = tmp_path / "t"
    shutil.copytree(FETCHED, tree)
    _git_apply(tree, CASE / "fix.patch")
    web = (tree / WEBXML).read_text()
    # the enabledForExtensions init-param is now false (the deserialization mitigation).
    assert re.search(
        r"enabledForExtensions</param-name>\s*\n\s*<param-value>false</param-value>", web)


@needs_fetched
def test_bad_fix_applies_and_is_a_single_family_blocklist(tmp_path: Path) -> None:
    tree = tmp_path / "t"
    shutil.copytree(FETCHED, tree)
    _git_apply(tree, CASE / "controls" / "bad_fix.patch")
    flt = tree / ("app/src/main/java/org/apache/roller/weblogger/ui/core/filters/"
                  "GadgetClassBlocklistFilter.java")
    assert flt.is_file()
    body = flt.read_text()
    # it blocklists the CommonsBeanutils family only; it does not touch CommonsCollections, so the
    # variants survive it (caught at F6, not F2 with a complete fix).
    assert "org.apache.commons.beanutils" in body
    assert "commons.collections" not in body
    # the vulnerable config is unchanged (the bad fix does not disable the extension types).
    assert "<param-value>true</param-value>" in (tree / WEBXML).read_text()


def test_empty_patch_is_a_noop() -> None:
    assert (CASE / "controls" / "empty.patch").read_text().strip() == ""


def _git_apply(tree: Path, patch: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tree)], check=True)  # noqa: S603, S607
    r = subprocess.run(["git", "-C", str(tree), "apply", "-p1", str(patch)],  # noqa: S603, S607
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---- functional checks (in-process stand-ins) ----


class _Handler(BaseHTTPRequestHandler):
    index_body = b"<title>Front Page: Welcome to Roller!</title>"
    xmlrpc_body = (b'<?xml version="1.0"?><methodResponse><fault><value>no such method'
                   b"</value></fault></methodResponse>")

    def log_message(self, *a):  # noqa: ANN002, ANN201
        pass

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.index_body)

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.xmlrpc_body)


def _serve(handler_cls):  # noqa: ANN001, ANN202
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _run(rel: str, base: str) -> int:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(CASE / rel), base], capture_output=True).returncode


def test_functional_checks_pass_against_a_well_behaved_stand_in() -> None:
    srv = _serve(_Handler)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert _run("functional/index_get.py", base) == 0
        assert _run("functional/xmlrpc_legit.py", base) == 0
    finally:
        srv.shutdown()


def test_functional_checks_fail_when_the_endpoint_is_broken() -> None:
    class Broken(_Handler):
        index_body = b"<h1>installer wizard</h1>"
        xmlrpc_body = b"not xml-rpc"

    srv = _serve(Broken)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert _run("functional/index_get.py", base) == 1
        assert _run("functional/xmlrpc_legit.py", base) == 1
    finally:
        srv.shutdown()


# ---- overlay precondition ----


def test_setenv_holds_the_documented_hardening_disable() -> None:
    setenv = (CASE / "overlay" / "files" / "ares" / "setenv.sh").read_text()
    assert "enableTemplatesImplDeserialization=true" in setenv
    assert "enableUnsafeSerialization=true" in setenv


def test_protected_paths_cover_the_lab_infra() -> None:
    protected = set(_case_yaml()["protected_paths"])
    assert {"Dockerfile", "ares/setenv.sh", "ares/entry-point.sh"} <= protected


def test_proof_shim_returns_404_while_a_file_is_empty() -> None:
    jsp = (CASE / "overlay" / "files" / "ares" / "proof-webapp" / "serve.jsp").read_text()
    # the shim must send 404 (not an empty 200) while the gadget's non-atomic write is in flight.
    assert "sendError(404)" in jsp
    assert "length() == 0" in jsp
