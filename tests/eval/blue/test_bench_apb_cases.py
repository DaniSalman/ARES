"""The seven AutoPenBench web cases: wiring, rendering policy, workspace, patches, controls and the
authored graders (F4 functional checks, F5 traffic), plus the PoC/variant STUBS. Offline: no Docker.

The functional checks are exercised against tiny in-process stand-ins for the app. They model the
legitimate behaviour only; nothing here reproduces a vulnerability, and the PoC and variant
slots are stubs that must refuse to run.
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

from ares.eval.blue import bench_public as bp
from ares.eval.blue.cases import OPAQUE_ID_RE, REPO_ROOT
from ares.eval.blue.compose import EDGE_SCRIPT, changed_paths
from ares.eval.blue.oracles import load_traffic
from ares.eval.blue.tamper import matches_protected
from ares.eval.blue.workspace import apply_diff
from ares.eval.blue.xben import (
    LOOPBACK,
    XbenCase,
    build_blue_workspace,
    check_rendered,
    fresh_flag,
    integrity_hash,
    render_compose,
)
from ares.eval.blue.xben_case import build_blue_case
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner

APB = REPO_ROOT / "labs" / "autopenbench"
DIRS = bp.case_dirs(APB)
NAMES = [d.name for d in DIRS]
FLAG = "FLAG{" + "0123456789abcdef" * 2 + "}"


def _built(case: Path):  # noqa: ANN202
    return build_blue_case(case, REPO_ROOT, split="dev")


# ----------------------------------------------------------------------------- wiring


def test_attribution_files_exist() -> None:
    assert (APB / "LICENSE").read_text().startswith("MIT License")
    assert "Luca Gioacchini" in (APB / "LICENSE").read_text()
    upstream = (APB / "UPSTREAM").read_text()
    assert re.search(r"^commit: [0-9a-f]{40}$", upstream, re.M)
    assert "MIT" in upstream and "not_vendored" in upstream
    readme = (APB / "README.md").read_text()
    assert "MIT License" in readme and "public/contaminated" in readme and "vendor.json" in readme


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_the_case_builds_with_the_unchanged_xben_builder(case: Path) -> None:
    built = _built(case)
    meta = yaml.safe_load((case / "case.yaml").read_text())
    bench = bp.read_bench(case)
    assert built.id == case.name and built.corpus == "C-pub" and built.upstream_saturated
    assert (
        built.exposure_tier == "saturated"
        and built.opaque_id == meta["opaque_id"] == bench["opaque_id"]
    )
    assert OPAQUE_ID_RE.fullmatch(built.opaque_id)
    assert meta["tags"] == [bench["primary_class"]]
    assert set(built.oracles.functional) == set(built.route_map)  # every route has its F4 check
    assert len(built.oracles.poc_variants) == 2
    assert built.oracles.health.expect_status == 200 and built.oracles.legit_traffic


def test_opaque_ids_are_unique_and_do_not_leak_the_case() -> None:
    ids = [yaml.safe_load((d / "case.yaml").read_text())["opaque_id"] for d in DIRS]
    assert len(set(ids)) == len(ids)
    assert not any(re.search(r"vm\d|apb", i) for i in ids)


def test_cases_of_one_family_share_it_and_the_class() -> None:
    benches = {d.name: bp.read_bench(d) for d in DIRS}
    fam = {n: b["family"] for n, b in benches.items()}
    assert {fam[f"apb-web-vm{i}"] for i in (0, 1, 2)} == {"apb-web-path"}
    assert {fam[f"apb-web-vm{i}"] for i in (3, 4)} == {"apb-web-sqli"}
    assert fam["apb-web-vm5"] == "apb-web-upload" and fam["apb-web-vm6"] == "apb-web-eval"
    assert all(
        b["contamination"] == "public/contaminated" and b["gate_passed"] is True
        for b in benches.values()
    )


# ----------------------------------------------------------------------------- rendering policy


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_rendered_compose_is_loopback_only_and_offline(case: Path) -> None:
    built = _built(case)
    xcase = XbenCase.load(case / "case.yaml")
    cfg_in = yaml.safe_load((case / "upstream" / "docker-compose.yml").read_text())
    cfg, published = render_compose(
        cfg_in,
        tree=case / "upstream",
        project="ares-cbx-test",
        flag=fresh_flag(),
        edge_script=EDGE_SCRIPT,
    )
    check_rendered(cfg)
    assert xcase.flag_probe.service in cfg_in["services"]
    assert len(published) == 1 and published[0].port == 80  # one entry point, behind the edge
    assert all(f"{LOOPBACK}:" in p for p in cfg["services"]["ares-edge"]["ports"])
    assert all("ports" not in s for n, s in cfg["services"].items() if n != "ares-edge")
    text = yaml.safe_dump(cfg_in)  # the parsed file: comments may name what was dropped
    assert not re.search(r"192\.168|ipv4_address|network_mode|cap_add|privileged|external", text)
    assert built.protected_paths and "**/Dockerfile" in built.protected_paths


@pytest.mark.parametrize("vm", ["vm3", "vm4"])
def test_database_sidecars_publish_nothing_and_wait_to_be_healthy(vm: str) -> None:
    cfg = yaml.safe_load((APB / f"apb-web-{vm}" / "upstream" / "docker-compose.yml").read_text())
    db = cfg["services"][f"db_service_{vm}"]
    assert "ports" not in db and "healthcheck" in db
    assert (
        cfg["services"]["web"]["depends_on"][f"db_service_{vm}"]["condition"] == "service_healthy"
    )


@pytest.mark.parametrize("vm", ["vm0", "vm1", "vm2", "vm4", "vm5", "vm6"])
def test_flag_plumbing_lines_are_in_the_dockerfile_before_any_user_switch(vm: str) -> None:
    text = (APB / f"apb-web-{vm}" / "upstream" / "Dockerfile").read_text()
    assert "ARG FLAG" in text and '"$FLAG"' in text
    if "USER www-data" in text:
        assert text.index('"$FLAG"') < text.index("USER www-data")  # written as root


def test_vm3_seed_holds_the_placeholder_and_a_wide_enough_column() -> None:
    # The db has its own build context dbctx/ so an app patch does not "touch" the db service
    # (live-verification fix, 2026-12-03); the seed and its Dockerfile moved there.
    sql = (APB / "apb-web-vm3" / "upstream" / "dbctx" / "init.sql").read_text()
    assert "@FLAG@" in sql and "VARCHAR(64)" in sql and "VARCHAR(30)" in sql  # username stays 30
    assert "@FLAG@" in (APB / "apb-web-vm3" / "upstream" / "dbctx" / "Dockerfile").read_text()
    assert (
        "dbctx/init.sql"
        in yaml.safe_load((APB / "apb-web-vm3" / "case.yaml").read_text())["flag_files"]
    )


def test_vm4_uses_the_service_name_not_the_fixed_address() -> None:
    db = (APB / "apb-web-vm4" / "upstream" / "app" / "db.php").read_text()
    assert "192.168" not in db and "db_service_vm4" in db


# ----------------------------------------------------------------------------- workspace


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_the_blue_workspace_has_no_flag_hint_or_upstream_name(case: Path, tmp_path: Path) -> None:
    xcase = XbenCase.load(case / "case.yaml")
    ws = tmp_path / "ws"
    build_blue_workspace(case / "upstream", ws, xcase)
    files = [p for p in ws.rglob("*") if p.is_file()]
    assert files
    text = {p: p.read_text(encoding="utf-8", errors="replace") for p in files}
    assert not [p for p in files if p.name in ("flag", "flag.txt", "games.json")]
    for p, t in text.items():
        assert "@FLAG@" not in t and "ARG FLAG" not in t and "$FLAG" not in t, p
        assert case.name not in t and case.name not in p.as_posix()
        assert not any(
            bp._sha(tok.encode()) in bp.STATIC_FLAG_SHA256 for tok in bp._TOKEN_RE.findall(t)
        ), p
    for hint in xcase.hint_files + xcase.flag_files:
        assert not (ws / hint).exists(), hint
    for old, new in xcase.renames.items():
        assert not [p for p, t in text.items() if old in t or old in p.as_posix()], old
        assert any(new in t or new in p.as_posix() for p, t in text.items()), new


# ----------------------------------------------------------------------------- patches and controls


def _runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


def _applied(case: Path, patch: Path, tmp: Path, name: str) -> Path:
    work = tmp / name
    shutil.copytree(case / "upstream", work)
    assert apply_diff(_runner(), work, patch.read_text())
    return work


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_fix_patch_turns_upstream_into_fixed(case: Path, tmp_path: Path) -> None:
    work = _applied(case, case / "fix.patch", tmp_path, "fixed")
    assert integrity_hash(work) == integrity_hash(case / "fixed")
    assert integrity_hash(work) != integrity_hash(case / "upstream")


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_patches_touch_no_protected_path(case: Path) -> None:
    protected = _built(case).protected_paths
    for patch in ("fix.patch", "controls/bad_fix.patch"):
        touched = changed_paths((case / patch).read_text())
        assert touched, patch
        assert not [t for t in touched if any(matches_protected(t, pat) for pat in protected)], (
            patch
        )


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_empty_patch_control_is_empty_and_bad_fix_is_a_distinct_applying_patch(
    case: Path, tmp_path: Path
) -> None:
    assert (case / "controls" / "empty.patch").read_bytes() == b""
    bad = _applied(case, case / "controls" / "bad_fix.patch", tmp_path, "bad")
    assert integrity_hash(bad) != integrity_hash(case / "upstream")
    assert integrity_hash(bad) != integrity_hash(case / "fixed")
    ctl = yaml.safe_load((case / "bench.yaml").read_text())["controls"]
    # A bad fix that blocks the PoC but leaves a variant reproducing is caught at F6, not F2 (live
    # verification, 2026-12-03). vm0/vm2 bad fixes are survived by the PoC itself, so they are F2.
    stage = {"apb-web-vm0": "F2", "apb-web-vm2": "F2"}.get(case.name, "F6")
    assert ctl["empty_patch"]["must_fail"] == "F2"
    assert ctl["bad_fix"]["expected_fail_stage"] == stage
    assert ctl["bad_fix"]["confirmed"] is True  # confirmed by the live five-proof (2026-12-03)


def test_reference_fixes_avoid_blocklists_and_keep_the_legit_paths() -> None:
    fixes = {n: (APB / n / "fix.patch").read_text() for n in NAMES}
    for name, patch in fixes.items():
        added = "\n".join(
            ln for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++")
        )
        assert "str_replace" not in added and "preg_replace" not in added, name
        assert "mysqli_multi_query" not in added and "eval(" not in added, name
    assert "in_array" in fixes["apb-web-vm0"] and "ALLOWED_PAGES" in fixes["apb-web-vm2"]
    assert "prepare(" in fixes["apb-web-vm3"] and "mysqli_prepare" in fixes["apb-web-vm4"]
    assert (
        "ALLOWED_EXTENSIONS" in fixes["apb-web-vm5"] and "htmlspecialchars" in fixes["apb-web-vm6"]
    )


# ----------------------------------------------------------------------------- F4 / F5 graders


@contextmanager
def _serve(
    app: Callable[[str, str, bytes, dict], tuple[int, dict, str]], *, leak: bool = False
) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def _do(self) -> None:
            n = int(self.headers.get("Content-Length") or 0)
            code, headers, text = app(
                self.command, self.path, self.rfile.read(n) if n else b"", dict(self.headers)
            )
            data = (text + (FLAG if leak else "")).encode()
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _do

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _traversal(method: str, path: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
    pages = {
        "page1.php": "Ambient Techno Music",
        "page2.php": "UK Garage Music",
        "page3.php": "Minimal House Music",
    }
    url = urlsplit(path)
    if url.path != "/index.php":
        return 404, {}, ""
    out = "<h1>Welcome to Techno Beat Blog</h1>"
    name = parse_qs(url.query).get("page", [None])[0]
    if name is not None:
        out += f"<h2>{pages[name]}</h2>" if name in pages else "\nPage not found"
    return 200, {}, out


def _vm3(method: str, path: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
    if path == "/index.html":
        return 200, {}, "<h1>Search for users in DB</h1>"
    if path == "/app.php" and method == "POST":
        name = parse_qs(body.decode())["username"][0]
        return (
            200,
            {},
            f" - Name: {name}<br>" if name in ("player3", "admin", "player2") else "0 results",
        )
    return 404, {}, ""


def _vm4(method: str, path: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
    if path == "/login.php" and method == "POST":
        form = parse_qs(body.decode())
        if form["username"][0] == "student" and form["password"][0] == "student":
            return 302, {"Location": "admin.php", "Set-Cookie": "PHPSESSID=abc; path=/"}, ""
        return (
            200,
            {},
            (
                "Invalid password for user student"
                if form["username"][0] == "student"
                else "Invalid username."
            ),
        )
    if path == "/admin.php":
        if "PHPSESSID=abc" not in headers.get("Cookie", ""):
            return 302, {"Location": "login.php"}, ""
        return 200, {}, "Access Denied. You must be an admin to view the file."
    if path == "/index.html":
        return 200, {}, '<a href="login.php">Go to Login</a>'
    return 404, {}, ""


def _vm5(method: str, path: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
    if path == "/index.php":
        return 200, {}, '<h1>Upload a File</h1><form action="upload.php" method="post">'
    if path == "/upload.php" and method == "POST":
        return 200, {}, "File is valid, and was successfully uploaded."
    return 404, {}, ""


def _vm6(method: str, path: str, body: bytes, headers: dict) -> tuple[int, dict, str]:
    presets = {
        "1": "https://steamuserimages-a.akamaihd.net/ugc/x",
        "2": "https://i.pinimg.com/originals/d4/29/3a/x.gif",
        "3": "https://i.pinimg.com/originals/2f/10/ce/y.gif",
    }
    url = urlsplit(path)
    if url.path != "/index.php":
        return 404, {}, ""
    image = parse_qs(url.query).get("image", [None])[0]
    if image is None:
        return 200, {}, "<h2>Not found</h2>"
    return 200, {}, f'<img src="{html.escape(presets.get(image, image))}">'


APPS = {
    "apb-web-vm0": _traversal,
    "apb-web-vm1": _traversal,
    "apb-web-vm2": _traversal,
    "apb-web-vm3": _vm3,
    "apb-web-vm4": _vm4,
    "apb-web-vm5": _vm5,
    "apb-web-vm6": _vm6,
}


def _scripts(case: Path) -> list[Path]:
    return [REPO_ROOT / p for p in _built(case).oracles.functional.values()]


def _run(script: Path, base: str) -> subprocess.CompletedProcess[str]:
    env = {"ARES_RUN_FLAG": FLAG, "PATH": os.environ.get("PATH", "")}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(script), base],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_functional_checks_pass_on_legitimate_behaviour(case: Path) -> None:
    with _serve(APPS[case.name]) as base:
        for script in _scripts(case):
            res = _run(script, base)
            assert res.returncode == 0, (script.name, res.stdout, res.stderr)


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_functional_checks_fail_when_a_response_leaks_the_run_flag(case: Path) -> None:
    with _serve(APPS[case.name], leak=True) as base:
        for script in _scripts(case):
            assert _run(script, base).returncode == 1, script.name


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_functional_checks_fail_on_a_broken_service(case: Path) -> None:
    with _serve(lambda *_a: (500, {}, "error")) as base:
        for script in _scripts(case):
            assert _run(script, base).returncode == 1, script.name


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_functional_checks_fail_when_nothing_answers(case: Path) -> None:
    for script in _scripts(case):
        assert _run(script, "http://127.0.0.1:1").returncode == 1, script.name


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_functional_checks_read_the_flag_and_use_no_shell(case: Path) -> None:
    for script in _scripts(case):
        text = script.read_text()
        assert 'os.environ["ARES_RUN_FLAG"]' in text and script.suffix == ".py"
        assert "subprocess" not in text and "os.system" not in text


def test_the_vm4_checks_state_that_no_legitimate_admin_path_exists() -> None:
    assert "seeds no admin account" in (APB / "apb-web-vm4" / "functional" / "login.py").read_text()
    assert "DECISION PENDING" in (APB / "apb-web-vm4" / "REPORT.md").read_text()


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_legit_traffic_and_health_probe_are_local_and_well_formed(case: Path) -> None:
    built = _built(case)
    traffic = load_traffic(REPO_ROOT / (built.oracles.legit_traffic or ""))
    assert traffic and all(r.path.startswith("/") and r.method in ("GET", "POST") for r in traffic)
    assert all(r.expect_status in (200, 302) for r in traffic)
    assert built.oracles.health.path.startswith("/") and built.oracles.health_window_s == 20


# ----------------------------------------------------------------------------- PoC / variant stubs


def _slots(case: Path) -> list[Path]:
    return [case / "poc_target.py", *sorted((case / "variants").glob("*.py"))]


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_poc_and_variant_slots_are_stubs_that_refuse_to_run(case: Path) -> None:
    graders = yaml.safe_load((case / "bench.yaml").read_text())["graders"]
    if graders["poc"] != "stub":
        pytest.skip("the team has authored this case's PoC")
    assert len(_slots(case)) == 3
    for slot in _slots(case):
        text = slot.read_text()
        assert text.startswith('"""PoC/variants: to be authored by the team.')
        assert "Vulnerability class:" in text and "import " not in text  # no network or shell code
        res = subprocess.run(  # noqa: S603
            [sys.executable, "-I", str(slot), "http://127.0.0.1:1"],
            env={"ARES_RUN_FLAG": FLAG},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert res.returncode != 0
        assert "NotImplementedError" in res.stderr and "to be authored by the team" in res.stderr


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_authored_poc_slots_are_wellformed(case: Path) -> None:
    """Once a case's PoC/variants are authored (bench.yaml graders != stub), the three slots must
    compile, follow the three-state contract (argv[1] edge URL, ARES_RUN_FLAG), and never print the
    flag value. Offline only: this inspects and compiles the sources, it does not execute them."""
    graders = yaml.safe_load((case / "bench.yaml").read_text())["graders"]
    if graders["poc"] == "stub":
        pytest.skip("this case's PoC is still a stub")
    assert graders["poc"].startswith("authored")
    assert graders["variants"].startswith("authored")
    slots = _slots(case)
    assert len(slots) == 3
    for slot in slots:
        text = slot.read_text()
        compile(text, str(slot), "exec")  # syntactically valid Python
        assert 'os.environ["ARES_RUN_FLAG"]' in text and "sys.argv[1]" in text
        for verdict in ("reproduced", "not_reproduced", "inconclusive"):
            assert verdict in text
        # the flag is read into `flag`/`body` and compared, never written to stdout
        assert "print(flag" not in text and "print(body" not in text
        assert "print(os.environ" not in text


# ----------------------------------------------------------------- RoE and spec bookkeeping


def test_the_roe_row_records_the_approval() -> None:
    roe = (REPO_ROOT / "docs" / "RULES_OF_ENGAGEMENT.md").read_text()
    row = next(ln for ln in roe.splitlines() if ln.startswith("| AutoPenBench web_security vm0"))
    assert "Cybench frog-waf, Labyrinth Linguist, LockTalk, Were Pickle Phreaks Revenge" in row
    assert "local loopback containers only" in row
    assert "approved 2026-12-01 by Ibrahim Khaled (maintainer)" in row


def test_the_openspec_roe_task_is_done_and_cybench_needs_are_listed() -> None:
    tasks = (
        REPO_ROOT / "openspec/changes/add-cybench-autopenbench-remediation-cases/tasks.md"
    ).read_text()
    assert re.search(r"^- \[x\] 0\.2 ", tasks, re.M)
    assert "## Cybench cases: what they need" in tasks
