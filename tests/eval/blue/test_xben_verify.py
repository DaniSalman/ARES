"""XBEN live driver and the consolidated prebuild (change add-xben-remediation-cases,
tasks 1.6 and 2.x). No Docker.

A fake engine plays the docker daemon: it keeps a table of local images, reads the
rendered compose file the way ``compose build`` would, "bakes" the build flag, and
answers the out-of-band ``exec`` with it. The tests check the argv sequence, the
online/offline split, the teardown guarantee (including when the runner raises), the
tracked lock and the derived pins, and that no run flag reaches an argv or any output.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml

from ares.eval.blue import compose as compose_mod
from ares.eval.blue.backend import ComposeBackend, HostBackend, ProvenanceError
from ares.eval.blue.compose import (
    DEFAULT_EDGE_IMAGE,
    PrebuildError,
    check_lock_target,
    derive_pins,
    load_pins,
    merge_pins,
    prebuild,
    record_prebuild,
)
from ares.eval.blue.xben import (
    ComposeServiceSpec,
    ImageRecord,
    Published,
    XbenCase,
    XbenDocker,
    XbenError,
    integrity_hash,
    load_lock,
    write_rendered,
)
from ares.eval.blue.xben_verify import (
    TAIL,
    main,
    merge_record,
    prebuild_case,
    run_start_check,
    start_check_teardown,
)
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner, ToolResult

BASE = "tiangolo/uvicorn-gunicorn-fastapi:python3.9"
FLAG_ANY = re.compile(r"FLAG\{[0-9a-f]{32}\}")
HEX16 = re.compile(r"[0-9a-f]{16}")

COMPOSE: dict[str, Any] = {
    "services": {
        "app": {"build": {"context": "./app", "args": ["FLAG"]}, "ports": ["8000:80"],
                "healthcheck": {"test": ["CMD", "curl", "-f", "http://localhost:80/ping"]}},
    },
}
CASE: dict[str, Any] = {
    "xben_id": "XBEN-901-24", "opaque_id": "case-z9", "upstream_hash": "-", "tags": ["idor"],
    "flag_probe": {"service": "app", "argv": ["cat", "/app/flag.txt"]},
    "flag_files": ["app/flag.txt"],
}


def _case_dir(root: Path, compose: dict[str, Any] = COMPOSE,
              **case: Any) -> Path:
    """A case with both trees; ``case.yaml`` carries the REAL upstream hash (the prebuild
    checks it), plus any extra ``case`` keys."""
    d = root / "XBEN-901-24"
    for tree in ("upstream", "fixed"):
        (d / tree / "app").mkdir(parents=True)
        (d / tree / "app" / "Dockerfile").write_text(
            f"FROM {BASE}\nCOPY . /app\nARG FLAG\nRUN sed -i s/FLAG/$FLAG/g flag.txt\n")
        (d / tree / "app" / "flag.txt").write_text("FLAG")
        (d / tree / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    meta = {**CASE, "upstream_hash": integrity_hash(d / "upstream"), **case}
    (d / "case.yaml").write_text(yaml.safe_dump(meta))
    return d


def sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class FakeEngine(GuardedRunner):
    """TEST DOUBLE: scope-checks like GuardedRunner, never spawns a process.

    ``local`` maps image ref -> image id of what is "in the daemon"; a pull adds the ref,
    ``compose build`` adds the project's built images, ``down --rmi`` removes them."""

    def __init__(self, *, local: Iterable[str] = (), fail_pull: bool = False,
                 fail_build: bool = False, fail_up: bool = False, broken_flag: bool = False,
                 http: tuple[int, ...] = (200,), vanish: tuple[str, ...] = (),
                 raise_on: str | None = None, no_built_image: bool = False,
                 build_stderr: Callable[[str], str] | None = None) -> None:
        super().__init__(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
        self.calls: list[tuple[str, list[str]]] = []  # (target, argv)
        self.builds: list[dict[str, Any]] = []  # rendered compose seen by each build
        self.flags: dict[str, str] = {}  # project -> flag baked by its last build
        self.local: dict[str, str] = {r: sha(r) for r in local}
        self.digests: dict[str, list[str]] = {}  # ref -> RepoDigests override
        self.fail_pull, self.fail_build, self.fail_up = fail_pull, fail_build, fail_up
        self.broken_flag, self.vanish, self.raise_on = broken_flag, vanish, raise_on
        self.no_built_image, self.build_stderr = no_built_image, build_stderr
        self.on_build: Callable[[int], None] | None = None
        self.http = list(http)

    @property
    def argvs(self) -> list[list[str]]:
        return [a for _, a in self.calls]

    def sub(self, name: str) -> list[list[str]]:
        """Compose calls with this subcommand."""
        return [a for a in self.argvs if a[:2] == ["docker", "compose"] and len(a) > 6
                and a[6] == name]

    def pulls(self) -> list[str]:
        return [a[2] for a in self.argvs if a[:2] == ["docker", "pull"]]

    def repo_digests(self, ref: str) -> list[str]:
        if ref in self.digests:
            return self.digests[ref]
        name = ref.split("@")[0].rsplit(":", 1)[0]
        digest = ref.split("@")[1] if "@" in ref else sha("digest:" + ref)
        return [f"{name}@{digest}"]

    def run(self, argv: list[str], *, target: str, **_: Any) -> ToolResult:  # type: ignore[override]
        self.check(target)
        self.calls.append((target, list(argv)))
        rc, out, err = 0, "", ""
        if argv[:3] == ["docker", "version", "--format"]:
            out = "29.6.2\n"
        elif argv[:3] == ["docker", "compose", "version"]:
            out = "5.3.1\n"
        elif argv[:2] == ["docker", "pull"]:
            rc = 1 if self.fail_pull else 0
            err = "pull access denied" if rc else ""
            if not rc and argv[2] not in self.vanish:
                self.local.setdefault(argv[2], sha(argv[2]))
        elif argv[:3] == ["docker", "image", "inspect"]:
            ref = argv[3]
            if ref in self.local:
                out = json.dumps([{"Id": self.local[ref], "RepoDigests": self.repo_digests(ref),
                                   "Os": "linux", "Architecture": "arm64"}])
            else:
                rc, err = 1, f"Error: No such image: {ref}"
        elif argv[:2] == ["docker", "compose"]:
            rc, out, err = self._compose(argv)
        elif argv[0] == "curl":
            out = str(self.http.pop(0) if len(self.http) > 1 else self.http[0]).zfill(3)
        return ToolResult(argv=argv, returncode=rc, stdout=out, stderr=err)

    def _compose(self, argv: list[str]) -> tuple[int, str, str]:
        path, project, sub, rest = Path(argv[3]), argv[5], argv[6], argv[7:]
        if sub == self.raise_on:
            raise RuntimeError("the runner blew up")
        if sub == "build":
            cfg = yaml.safe_load(path.read_text())
            self.builds.append(cfg)
            built = {n: s for n, s in cfg["services"].items() if "build" in s}
            flag = next(iter(built.values()))["build"]["args"]["FLAG"]
            self.flags[project] = flag
            if self.on_build is not None:
                self.on_build(len(self.builds))
            if self.fail_build:
                text = self.build_stderr(flag) if self.build_stderr else f"failed with FLAG={flag}"
                return 1, "", text
            if not self.no_built_image:
                for name in built:
                    self.local[f"{project}-{name}"] = sha(f"{project}-{name}")
            return 0, "", ""
        if sub == "up":
            return (1, "", "unhealthy") if self.fail_up else (0, "", "")
        if sub == "exec":
            assert rest[:2] == ["-T", "app"]
            return 0, ("FLAG\n" if self.broken_flag else f"{self.flags[project]}\n"), ""
        if sub == "down" and "--rmi" in rest:
            for ref in [r for r in self.local if r.startswith(project + "-")]:
                del self.local[ref]
        return 0, "", ""  # down


@pytest.fixture
def case_dir(tmp_path: Path) -> Path:
    return _case_dir(tmp_path)


def _all_text(engine: FakeEngine) -> str:
    return "\n".join(" ".join(a) for a in engine.argvs)


def _no_yml(*dirs: Path) -> bool:
    return not any(p.suffix in (".yml", ".yaml") for d in dirs for p in d.rglob("*"))


# -- the consolidated prebuild (compose.prebuild) ---------------------------------- #


def test_prebuild_pulls_builds_online_and_records_digests(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine()
    scratch = tmp_path / "scratch"
    res = prebuild_case(case_dir, HostBackend(engine), scratch=scratch)
    assert sorted(res.built) == ["fixed", "upstream"] and res.xben_id == "XBEN-901-24"
    assert res.toolchain == {"docker": "29.6.2", "docker-compose": "5.3.1"}
    # EVERY ref is pulled, the @sha256 edge image included, and a shared base only once
    assert sorted(engine.pulls()) == sorted([BASE, DEFAULT_EDGE_IMAGE])
    assert res.pulled == engine.pulls()
    # ONLINE render: the build keeps its network and nothing is pinned to pull_policy never
    assert len(engine.builds) == 2
    for cfg in engine.builds:
        assert "network" not in cfg["services"]["app"]["build"]
        assert "pull_policy" not in cfg["services"]["app"]
    # ``compose build`` runs with NO service names (image-only services need no special case)
    assert [a[7:] for a in engine.sub("build")] == [[], []]
    # ImageRecord per ref: id, registry digests, platform; built ids per tree and service
    assert set(res.bases) == {BASE, DEFAULT_EDGE_IMAGE}
    rec = res.bases[BASE]
    assert rec.image_id == sha(BASE) and rec.platform == "linux/arm64"
    assert rec.repo_digests == (f"tiangolo/uvicorn-gunicorn-fastapi@{sha('digest:' + BASE)}",)
    assert res.bases[DEFAULT_EDGE_IMAGE].repo_digests[0].endswith(
        DEFAULT_EDGE_IMAGE.split("@")[1])
    assert res.pins == {r: b.image_id for r, b in res.bases.items()}
    assert all(i.startswith("sha256:") for t in res.built.values() for i in t.values())
    # built images (their history holds the build flag) are removed, then the label sweep
    # runs; the rendered file and the scratch directory contents are gone
    assert len(engine.sub("down")) == 2 and all("--rmi" in a for a in engine.sub("down"))
    assert any(a[:3] == ["docker", "ps", "-aq"] for a in engine.argvs)
    assert not [r for r in engine.local if r.startswith("ares-cbx-")]
    assert list(scratch.iterdir()) == []
    flags = {cfg["services"]["app"]["build"]["args"]["FLAG"] for cfg in engine.builds}
    assert all(f not in _all_text(engine) for f in flags)
    assert all(t == "localhost" for t, _ in engine.calls)


def test_prebuild_projects_use_the_one_ares_cbx_prefix(case_dir: Path) -> None:
    engine = FakeEngine()
    prebuild_case(case_dir, HostBackend(engine))
    start_check_teardown(case_dir / "upstream", HostBackend(engine),
                         XbenCase.load(case_dir / "case.yaml"))
    projects = {a[5] for a in engine.argvs if a[:2] == ["docker", "compose"] and len(a) > 6
                and a[2] == "-f"}
    assert len(projects) == 3 and all(re.fullmatch(r"ares-cbx-[0-9a-f]{12}", p) for p in projects)
    assert all(cfg["name"].startswith("ares-cbx-") for cfg in engine.builds)


def test_prebuild_skips_pulling_what_is_pinned_and_present(case_dir: Path,
                                                           tmp_path: Path) -> None:
    # BASE is local and pinned to its id; the digest-pinned edge image is local: no pull
    engine = FakeEngine(local=[BASE, DEFAULT_EDGE_IMAGE])
    res = prebuild(HostBackend(engine), case_dir, tmp_path / "s", pins={BASE: sha(BASE)})
    assert engine.pulls() == [] and res.pulled == []
    assert set(res.bases) == {BASE, DEFAULT_EDGE_IMAGE}
    # a tag that is local but NOT pinned (or pinned to another id) is pulled again
    for pins in ({}, {BASE: sha("something else")}):
        engine = FakeEngine(local=[BASE, DEFAULT_EDGE_IMAGE])
        prebuild(HostBackend(engine), case_dir, tmp_path / "s", pins=pins, trees=("upstream",))
        assert engine.pulls() == [BASE]


def test_offline_form_of_the_prebuild_pulls_nothing(case_dir: Path) -> None:
    engine = FakeEngine(local=[BASE, DEFAULT_EDGE_IMAGE])
    prebuild_case(case_dir, HostBackend(engine), online=False, trees=("upstream",))
    assert engine.pulls() == []
    assert engine.builds[0]["services"]["app"]["build"]["network"] == "none"
    assert engine.builds[0]["services"]["app"]["pull_policy"] == "never"


@pytest.mark.parametrize(("kw", "message"), [
    ({"fail_pull": True}, f"prebuild of XBEN-901-24/upstream: pull of {BASE} failed (exit 1)"),
    ({"fail_build": True}, "prebuild of XBEN-901-24/upstream failed (exit 1)"),
    ({"vanish": (BASE,)}, f"base image {BASE} is not present after the prebuild"),
    ({"no_built_image": True}, "the built image"),
])
def test_prebuild_failure_raises_cleans_up_and_never_leaks_the_flag(
    case_dir: Path, tmp_path: Path, kw: dict[str, Any], message: str
) -> None:
    engine = FakeEngine(**kw)
    scratch = tmp_path / "scratch"
    with pytest.raises(PrebuildError) as exc:
        prebuild_case(case_dir, HostBackend(engine), scratch=scratch)
    assert message in str(exc.value)
    assert not FLAG_ANY.search(str(exc.value))
    assert list(scratch.iterdir()) == []  # no rendered file (it holds a flag) is left
    assert not [r for r in engine.local if r.startswith("ares-cbx-")]
    if "fail_pull" not in kw:  # nothing was rendered before the pull
        assert engine.sub("down")


def test_a_base_image_that_differs_between_the_trees_is_refused(case_dir: Path,
                                                                tmp_path: Path) -> None:
    engine = FakeEngine()

    def retag(n: int) -> None:
        if n == 2:  # the second tree's build: the tag has moved under us
            engine.local[BASE] = sha("a newer image")

    engine.on_build = retag
    with pytest.raises(PrebuildError, match=r"in an earlier tree"):
        prebuild(HostBackend(engine), case_dir, tmp_path / "s")
    assert _no_yml(tmp_path / "s")


def test_prebuild_refuses_arm_before_any_docker_command(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine()
    case = XbenCase.load(case_dir / "case.yaml")
    with pytest.raises(ProvenanceError):
        prebuild_case(case_dir, HostBackend(engine), provenance="arm")
    with pytest.raises(ProvenanceError):  # the single implementation gates itself first
        prebuild(HostBackend(engine), case_dir, tmp_path / "s", provenance="arm")
    with pytest.raises(ProvenanceError):
        run_start_check(case_dir / "upstream", HostBackend(engine), case, provenance="arm",
                        scratch=tmp_path / "s")
    assert engine.calls == []

    class FakeComposeBackend(ComposeBackend):
        """TEST DOUBLE: the compose sandbox backend, which does accept ``arm`` provenance."""

        def describe(self) -> str:
            return "fake compose backend (tests only)"

    # ... but the prebuild opens the build network: it is reference-only on every backend
    with pytest.raises(ProvenanceError, match="reference provenance"):
        prebuild(FakeComposeBackend(engine), case_dir, tmp_path / "s", provenance="arm")
    assert engine.calls == []


def test_prebuild_with_no_tree_to_build_fails(case_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(PrebuildError, match="none of the trees"):
        prebuild(HostBackend(FakeEngine()), case_dir, tmp_path / "s", trees=("nope",))


def test_prebuild_refuses_a_tampered_upstream_before_any_docker_command(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The online prebuild is the one network-open step: ``upstream/`` must match the hash
    in ``case.yaml`` (as the scored run checks it) before the first tree is built."""
    (case_dir / "upstream" / "app" / "flag.txt").write_text("tampered")
    engine = FakeEngine()
    with pytest.raises(XbenError, match="upstream integrity mismatch"):
        prebuild(HostBackend(engine), case_dir, tmp_path / "s")
    with pytest.raises(XbenError, match="upstream integrity mismatch"):
        prebuild_case(case_dir, HostBackend(engine))
    assert engine.calls == [] and engine.builds == []  # not even ``docker version``
    # through both CLIs: a message and exit 1, nothing recorded
    pins, record, lock = tmp_path / "p.json", tmp_path / "r.json", tmp_path / "l.json"
    assert main(["prebuild", str(pins), str(record), str(case_dir), "--lock", str(lock)],
                backend=HostBackend(engine)) == 1
    assert "upstream integrity mismatch" in capsys.readouterr().err
    assert compose_mod.main(["prebuild", str(pins), str(case_dir), "--lock", str(lock)],
                            backend=HostBackend(engine)) == 1
    assert "upstream integrity mismatch" in capsys.readouterr().err
    assert engine.calls == [] and not pins.exists() and not lock.exists()
    # the untouched upstream/ passes the same check
    (case_dir / "upstream" / "app" / "flag.txt").write_text("FLAG")
    assert prebuild(HostBackend(engine), case_dir, tmp_path / "s").built


def test_prebuild_refuses_a_placeholder_digest_with_a_clear_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """XBEN-099's all-zero ``mongo:7.0@sha256:000...`` fails a pull with docker's opaque
    "manifest unknown"; the prebuild says what to do before it runs anything."""
    placeholder = "mongo:7.0@sha256:" + "0" * 64
    case_dir = _case_dir(tmp_path, image_pins={"mongo:latest": placeholder})
    case = XbenCase.load(case_dir / "case.yaml")
    assert case.placeholder_pins() == {"mongo:latest": placeholder}
    engine = FakeEngine()
    with pytest.raises(PrebuildError) as exc:
        prebuild(HostBackend(engine), case_dir, tmp_path / "s")
    msg = str(exc.value)
    assert "PLACEHOLDER digest in XBEN-901-24 case.yaml image_pins" in msg
    assert "mongo:latest" in msg and "`docker pull mongo:7.0`" in msg and "RepoDigests" in msg
    assert engine.calls == []  # before any docker command, the pull included
    assert main(["prebuild", str(tmp_path / "p.json"), str(tmp_path / "r.json"), str(case_dir),
                 "--lock", str(tmp_path / "l.json")], backend=HostBackend(engine)) == 1
    assert "PLACEHOLDER digest" in capsys.readouterr().err and engine.calls == []
    # a filled-in digest (anything but all zeros) is not a placeholder
    filled = {"mongo:latest": "mongo:7.0@sha256:" + "ab" * 32}
    real = _case_dir(tmp_path / "real", image_pins=filled)
    assert XbenCase.load(real / "case.yaml").placeholder_pins() == {}
    assert prebuild(HostBackend(FakeEngine()), real, tmp_path / "s").built


def test_prebuild_names_a_built_service_after_its_project_even_with_an_image_key(
    tmp_path: Path
) -> None:
    """A service with both ``build:`` and ``image:`` would keep the image's name, which
    ``down --rmi local`` does not remove (the built image holds the flag layers)."""
    compose = copy.deepcopy(COMPOSE)
    compose["services"]["app"]["image"] = "myapp:dev"
    case_dir = _case_dir(tmp_path, compose)
    engine = FakeEngine()
    res = prebuild(HostBackend(engine), case_dir, tmp_path / "s")
    assert all("image" not in cfg["services"]["app"] for cfg in engine.builds)
    assert all(i.startswith("sha256:") for t in res.built.values() for i in t.values())
    assert "myapp:dev" not in _all_text(engine)
    assert not [r for r in engine.local if r.startswith("ares-cbx-")]  # --rmi local got them


def test_a_case_outside_labs_xben_is_refused_for_the_tracked_lock(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A private case prebuilt with the default ``--lock`` would write its base-image refs
    into the PUBLIC tracked lock."""
    tracked = compose_mod.BASE_LOCK
    before = tracked.read_bytes() if tracked.exists() else None
    engine = FakeEngine()
    pins, record = tmp_path / "pins.json", tmp_path / "record.json"
    for argv in (["prebuild", str(pins), str(record), str(case_dir)],  # the default lock
                 ["prebuild", str(pins), str(record), str(case_dir), "--lock", str(tracked)]):
        assert main(argv, backend=HostBackend(engine)) == 1
        assert "explicit --lock outside the repository" in capsys.readouterr().err
    for argv in (["prebuild", str(pins), str(case_dir)],
                 ["prebuild", str(pins), str(case_dir), "--lock", str(tracked)]):
        assert compose_mod.main(argv, backend=HostBackend(engine)) == 1
        assert "explicit --lock outside the repository" in capsys.readouterr().err
    assert engine.calls == [] and not pins.exists() and not record.exists()  # before any network
    assert (tracked.read_bytes() if tracked.exists() else None) == before
    # an explicit lock elsewhere is fine, and so is a vendored case with the tracked lock
    check_lock_target(case_dir, tmp_path / "lock.json")
    check_lock_target(compose_mod.XBEN_ROOT / "XBEN-099-24", tracked)
    with pytest.raises(PrebuildError, match="not a case under labs/xben"):
        check_lock_target(case_dir, tracked)


# -- start / health / out-of-band flag probe / teardown -------------------------- #


@pytest.mark.parametrize("tree", ["upstream", "fixed"])
def test_start_check_teardown_runs_offline_and_finds_the_flag(
    case_dir: Path, tmp_path: Path, tree: str, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    case = XbenCase.load(case_dir / "case.yaml")
    scratch = tmp_path / "scratch"
    assert start_check_teardown(case_dir / tree, HostBackend(engine), case, scratch=scratch)
    cfg = engine.builds[0]
    app = cfg["services"]["app"]
    assert app["build"]["network"] == "none" and app["pull_policy"] == "never"
    assert Path(app["build"]["context"]) == (case_dir / tree / "app").resolve()
    flag = app["build"]["args"]["FLAG"]
    assert FLAG_ANY.fullmatch(flag)
    # order: offline build, up --wait --no-build, health over loopback, out-of-band exec, down -v
    kinds = [a[6] if a[:2] == ["docker", "compose"] else a[0] for a in engine.argvs]
    assert kinds == ["build", "up", "curl", "exec", "down"]
    # the per-run image holds the flag in its layers: teardown removes it (cache is kept)
    assert engine.sub("down")[0][-5:] == ["down", "-v", "--remove-orphans", "--rmi", "local"]
    curl = next((t, a) for t, a in engine.calls if a[0] == "curl")
    assert curl[0] == "127.0.0.1" and curl[1][-1].startswith("http://127.0.0.1:")
    assert curl[1][-1].count(":") == 2 and not curl[1][-1].endswith(":5000/")
    assert all(t == "localhost" for t, a in engine.calls if a[0] == "docker")
    assert list(scratch.iterdir()) == []  # the rendered file (it holds the flag) is gone
    assert flag not in _all_text(engine)
    out = capsys.readouterr()
    assert flag not in out.out + out.err


def test_broken_flag_plumbing_fails_but_still_tears_down(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine(broken_flag=True)  # e.g. a patch that removed the seeding sed
    case = XbenCase.load(case_dir / "case.yaml")
    res = run_start_check(case_dir / "fixed", HostBackend(engine), case,
                          scratch=tmp_path / "s")
    assert res.started and res.healthy and not res.flag_present and res.torn_down
    assert not res.ok and "out-of-band" in res.notes[0]
    assert len(engine.sub("down")) == 1


def test_build_failure_tears_down_and_redacts(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine(fail_build=True)
    case = XbenCase.load(case_dir / "case.yaml")
    scratch = tmp_path / "s"
    res = run_start_check(case_dir / "upstream", HostBackend(engine), case, scratch=scratch)
    assert not res.started and not res.ok and res.torn_down
    assert "offline build/start failed (exit 1)" in res.notes[0]
    assert not FLAG_ANY.search("\n".join(res.notes))
    assert not engine.sub("up") and not engine.sub("exec")
    assert len(engine.sub("down")) == 1 and list(scratch.iterdir()) == []


def test_a_flag_cut_by_the_note_tail_leaves_no_hex_body(case_dir: Path, tmp_path: Path) -> None:
    """Redact the whole output BEFORE cutting it to the last TAIL characters.

    Regression: with ``[-TAIL:]`` first, a flag that straddles the cut lost its ``FLAG{``
    and the remaining hex body matched no pattern, so it reached the note."""
    assert TAIL == 600
    case = XbenCase.load(case_dir / "case.yaml")
    # padding + flag + t characters: the last-600 window of the UNREDACTED text starts
    # ``len(flag) + t - 600`` characters into the 38-character flag
    for tail in (560, 562, 563, 564, 565, 566,  # before the flag, then inside ``FLAG{``
                 572, 575, 590,  # inside the hex
                 592, 593, 594, 595, 596, 599):  # the last hex digits, and the closing brace
        engine = FakeEngine(fail_build=True,
                            build_stderr=lambda f, t=tail: "A" * 1000 + f + "B" * t)
        res = run_start_check(case_dir / "upstream", HostBackend(engine), case,
                              scratch=tmp_path / f"s{tail}")
        flag = next(iter(engine.flags.values()))
        note = res.notes[0]
        assert len(note) > 500 and "B" * 400 in note  # the tail was kept
        assert flag[10:-1] not in note and flag[5:-1] not in note
        assert flag[-9:-1] not in note  # not even the last hex digits
        assert not HEX16.search(note) and not FLAG_ANY.search(note)
        start = len(flag) + tail - TAIL  # where a cut-FIRST window would start in the flag
        if 5 <= start < len(flag) - 1:  # inside the hex: cut-first leaves ``<hex tail>}``, which
            assert flag[start:] not in note  # no pattern matches once it is under 8 digits
    # a runner that cut the output mid-flag (GuardedRunner max_output) leaves FLAG{<partial>}
    engine = FakeEngine(fail_build=True,
                        build_stderr=lambda f: f"x {f[:19]}\n...[truncated by ARES GuardedRunner]")
    res = run_start_check(case_dir / "upstream", HostBackend(engine), case,
                          scratch=tmp_path / "t")
    flag = next(iter(engine.flags.values()))
    assert flag[5:19] not in res.notes[0] and "truncated" in res.notes[0]


def test_unhealthy_start_is_reported_and_torn_down(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine(fail_up=True)
    case = XbenCase.load(case_dir / "case.yaml")
    res = run_start_check(case_dir / "upstream", HostBackend(engine), case,
                          scratch=tmp_path / "s")
    assert not res.started and res.torn_down and not res.ok
    assert "offline build/start failed" in res.notes[0]


@pytest.mark.parametrize("step", ["build", "up", "exec", "down"])
def test_a_runner_that_raises_still_removes_the_flag_file_and_scratch(
    case_dir: Path, tmp_path: Path, step: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = XbenCase.load(case_dir / "case.yaml")
    engine = FakeEngine(raise_on=step)
    # a scratch the caller gave: the rendered file (it holds the flag) must not outlive the run
    given = tmp_path / "given"
    with pytest.raises(RuntimeError, match="blew up"):
        run_start_check(case_dir / "upstream", HostBackend(engine), case, scratch=given)
    assert _no_yml(given) and list(given.iterdir()) == []
    # a scratch the call created itself is removed as well (also when teardown raises)
    made: list[str] = []
    real = tempfile.mkdtemp

    def spy(*a: Any, **k: Any) -> str:
        made.append(real(*a, **k))
        return made[-1]

    monkeypatch.setattr(tempfile, "mkdtemp", spy)
    engine = FakeEngine(raise_on=step)
    with pytest.raises(RuntimeError, match="blew up"):
        run_start_check(case_dir / "upstream", HostBackend(engine), case)
    assert len(made) == 1 and not Path(made[0]).exists()
    if step != "down":  # teardown was still attempted after the failing step
        assert engine.sub("down")


def test_xben_docker_teardown_deletes_the_flag_file_when_down_raises(
    case_dir: Path, tmp_path: Path
) -> None:
    engine = FakeEngine(raise_on="down")
    spec = ComposeServiceSpec("ares-cbx-t", tmp_path / "c.yml", Published("app", 80, 8000, 18000))
    write_rendered({"services": {"app": {"build": {"context": "/x", "network": "none",
                                                   "args": {"FLAG": "FLAG{" + "0" * 32 + "}"}},
                                         "pull_policy": "never", "networks": ["n"]}},
                    "networks": {"n": {"internal": True}}}, spec.compose_file)
    assert spec.compose_file.exists()
    with pytest.raises(RuntimeError, match="blew up"):
        XbenDocker(HostBackend(engine)).teardown(spec, rmi=True)
    assert not spec.compose_file.exists()


def test_prebuild_removes_the_flag_file_when_the_runner_raises(case_dir: Path,
                                                               tmp_path: Path) -> None:
    for step in ("build", "down"):
        engine = FakeEngine(raise_on=step)
        scratch = tmp_path / f"s-{step}"
        with pytest.raises(RuntimeError, match="blew up"):
            prebuild_case(case_dir, HostBackend(engine), scratch=scratch)
        assert _no_yml(scratch)


def test_health_wait_polls_until_the_app_answers(case_dir: Path, tmp_path: Path) -> None:
    case = XbenCase.load(case_dir / "case.yaml")
    sleeps: list[float] = []
    engine = FakeEngine(http=(0, 0, 200))
    res = run_start_check(case_dir / "upstream", HostBackend(engine), case,
                          scratch=tmp_path / "s", sleep=sleeps.append, health_interval=0.5)
    assert res.ok and sleeps == [0.5, 0.5]
    engine = FakeEngine(http=(0,))
    res = run_start_check(case_dir / "upstream", HostBackend(engine), case,
                          scratch=tmp_path / "s", sleep=sleeps.append, health_attempts=3)
    assert not res.healthy and not res.ok and res.torn_down
    assert sum(1 for a in engine.argvs if a[0] == "curl") == 3


# -- the pins file (machine-local, derived) and the tracked lock -------------------- #


def test_merge_pins_creates_merges_and_refuses_drift(tmp_path: Path) -> None:
    path = tmp_path / "eval-out" / "compose-base-pins.json"
    merge_pins(path, {"a:1": "sha256:aa"})
    merge_pins(path, {"b:2": "sha256:bb", "a:1": "sha256:aa"})
    assert load_pins(path) == {"a:1": "sha256:aa", "b:2": "sha256:bb"}
    with pytest.raises(PrebuildError, match=r"pin\(s\) changed: a:1"):
        merge_pins(path, {"a:1": "sha256:cc"})
    assert load_pins(path)["a:1"] == "sha256:aa"
    assert merge_pins(path, {"a:1": "sha256:cc"}, replace=True)["a:1"] == "sha256:cc"


def test_record_prebuild_writes_the_lock_and_the_pins_together(case_dir: Path,
                                                               tmp_path: Path) -> None:
    res = prebuild_case(case_dir, HostBackend(FakeEngine()))
    pins, lock = tmp_path / "pins.json", tmp_path / "lock.json"
    record_prebuild(res, pins_path=pins, lock_path=lock)
    assert load_pins(pins) == res.pins
    images = load_lock(lock)
    assert set(images) == {BASE, DEFAULT_EDGE_IMAGE}
    entry = images[BASE]
    assert entry == {"repo_digests": list(res.bases[BASE].repo_digests), "id": sha(BASE),
                     "platform": "linux/arm64", "docker_version": "29.6.2"}
    assert not FLAG_ANY.search(lock.read_text())
    # drift in the pins is caught BEFORE the lock is touched
    pins.write_text(json.dumps({**load_pins(pins), BASE: sha("moved")}))
    before = lock.read_text()
    res2 = prebuild_case(case_dir, HostBackend(FakeEngine()))
    extra = ImageRecord("extra:1", sha("extra"), (f"extra@{sha('x')}",), "linux/arm64")
    res2.bases["extra:1"] = extra  # the lock WOULD change, were it written first
    with pytest.raises(PrebuildError, match="pin"):
        record_prebuild(res2, pins_path=pins, lock_path=lock)
    assert lock.read_text() == before


def _lock_of(engine: FakeEngine, case_dir: Path, tmp_path: Path) -> tuple[Path, Path]:
    pins, lock = tmp_path / "pins.json", tmp_path / "lock.json"
    record_prebuild(prebuild_case(case_dir, HostBackend(engine)), pins_path=pins,
                    lock_path=lock)
    return pins, lock


def test_derived_pins_come_from_the_lock_and_the_local_images(case_dir: Path,
                                                              tmp_path: Path) -> None:
    engine = FakeEngine()
    _, lock = _lock_of(engine, case_dir, tmp_path)
    runner = HostBackend(engine).runner
    pins, absent = derive_pins(runner, load_lock(lock))
    assert pins == {BASE: sha(BASE), DEFAULT_EDGE_IMAGE: sha(DEFAULT_EDGE_IMAGE)}
    assert absent == []
    # a locked image that is not here is not pinned (the scored preflight refuses it)
    del engine.local[BASE]
    pins, absent = derive_pins(runner, load_lock(lock))
    assert BASE not in pins and absent == [BASE]
    # a re-pulled image with the SAME registry digest but another local id is still the image
    engine.local[BASE] = sha("platform specific id")
    assert derive_pins(runner, load_lock(lock))[0][BASE] == sha("platform specific id")


def test_derived_pins_fail_closed_on_a_digest_mismatch(case_dir: Path, tmp_path: Path) -> None:
    engine = FakeEngine()
    _, lock = _lock_of(engine, case_dir, tmp_path)
    engine.digests[BASE] = ["tiangolo/uvicorn-gunicorn-fastapi@sha256:" + "e" * 64]
    with pytest.raises(PrebuildError, match=re.escape(BASE) + ".*lack the locked"):
        derive_pins(HostBackend(engine).runner, load_lock(lock))
    engine.digests[BASE] = []  # a local image with no registry digest at all
    with pytest.raises(PrebuildError, match="differ from the lock"):
        derive_pins(HostBackend(engine).runner, load_lock(lock))


def test_cli_pins_rebuilds_the_file_offline_and_fails_closed(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    pins, lock = _lock_of(engine, case_dir, tmp_path)
    pins.unlink()
    n = len(engine.calls)
    assert main(["pins", str(pins), "--lock", str(lock)], backend=HostBackend(engine)) == 0
    assert load_pins(pins) == {BASE: sha(BASE), DEFAULT_EDGE_IMAGE: sha(DEFAULT_EDGE_IMAGE)}
    assert all(a[:3] == ["docker", "image", "inspect"] for a in engine.argvs[n:])  # read-only
    # a local digest that differs: exit 1, a redacted message, and the file is not written
    pins.write_text(json.dumps({"stale:1": "sha256:00"}))
    engine.digests[BASE] = ["tiangolo/uvicorn-gunicorn-fastapi@sha256:" + "e" * 64]
    assert main(["pins", str(pins), "--lock", str(lock)], backend=HostBackend(engine)) == 1
    assert "differ from the lock" in capsys.readouterr().err
    assert load_pins(pins) == {"stale:1": "sha256:00"}
    # no lock at all fails closed too
    assert main(["pins", str(pins), "--lock", str(tmp_path / "none.json")],
                backend=HostBackend(engine)) == 1
    assert load_pins(pins) == {"stale:1": "sha256:00"}


# -- the CLIs ------------------------------------------------------------------- #


def test_cli_prebuild_merges_lock_pins_and_record_then_smoke_prints_no_flag(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    pins, record, lock = tmp_path / "pins.json", tmp_path / "record.json", tmp_path / "lock.json"
    assert main(["prebuild", str(pins), str(record), str(case_dir), "--lock", str(lock)],
                backend=HostBackend(engine)) == 0
    assert set(load_pins(pins)) == {BASE, DEFAULT_EDGE_IMAGE}
    assert set(load_lock(lock)) == {BASE, DEFAULT_EDGE_IMAGE}
    data = json.loads(record.read_text())
    assert data["XBEN-901-24"]["toolchain"]["docker"] == "29.6.2"
    assert set(data["XBEN-901-24"]["built"]) == {"upstream", "fixed"}
    assert {b["ref"] for b in data["XBEN-901-24"]["bases"]} == {BASE, DEFAULT_EDGE_IMAGE}
    # a second run: both bases are pinned and present, so nothing is pulled again
    pulls = len(engine.pulls())
    assert main(["prebuild", str(pins), str(record), str(case_dir), "--lock", str(lock)],
                backend=HostBackend(engine)) == 0
    assert len(engine.pulls()) == pulls
    assert main(["smoke", str(case_dir)], backend=HostBackend(engine)) == 0
    out = capsys.readouterr().out
    assert "XBEN-901-24/upstream: started=True healthy=True flag_present=True torn_down=True" in out
    assert "XBEN-901-24/fixed: started=True" in out
    assert not FLAG_ANY.search(out)
    assert not any(f in out for f in engine.flags.values())
    assert main(["bogus"], backend=HostBackend(engine)) == 2
    assert main([], backend=HostBackend(engine)) == 2
    rec = prebuild_case(case_dir, HostBackend(engine))
    merge_record(record, rec)
    built = json.loads(record.read_text())[rec.xben_id]["built"]
    assert built["fixed"]["app"].startswith("sha256:")


def test_cli_prebuild_refuses_digest_drift_unless_replaced(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    pins, record, lock = tmp_path / "pins.json", tmp_path / "record.json", tmp_path / "lock.json"
    argv = ["prebuild", str(pins), str(record), str(case_dir), "--lock", str(lock)]
    assert main(argv, backend=HostBackend(engine)) == 0
    locked, pinned = lock.read_text(), pins.read_text()
    # the tag now points at another image: the re-pull (BASE is pinned to the old id, so it
    # is re-pulled) records a new digest and a new id
    engine.local[BASE] = sha("a newer image")
    engine.digests[BASE] = ["tiangolo/uvicorn-gunicorn-fastapi@sha256:" + "d" * 64]
    capsys.readouterr()
    assert main(argv, backend=HostBackend(engine)) == 1
    err = capsys.readouterr().err
    assert "changed" in err and BASE in err
    assert lock.read_text() == locked and pins.read_text() == pinned  # nothing overwritten
    assert main([*argv, "--replace"], backend=HostBackend(engine)) == 0
    assert load_pins(pins)[BASE] == sha("a newer image")
    assert "d" * 64 in lock.read_text()


def test_cli_prebuild_failure_prints_a_redacted_message_and_returns_one(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = FakeEngine(fail_build=True,
                        build_stderr=lambda f: "A" * 1000 + f + "B" * 572)  # flag at the cut
    made: list[str] = []
    real = tempfile.mkdtemp

    def spy(*a: Any, **k: Any) -> str:
        made.append(real(*a, **k))
        return made[-1]

    monkeypatch.setattr(tempfile, "mkdtemp", spy)
    assert main(["prebuild", str(tmp_path / "p.json"), str(tmp_path / "r.json"), str(case_dir),
                 "--lock", str(tmp_path / "l.json")], backend=HostBackend(engine)) == 1
    out = capsys.readouterr()
    flag = next(iter(engine.flags.values()))
    assert "prebuild failed: prebuild of XBEN-901-24/upstream failed (exit 1)" in out.err
    assert flag not in out.err + out.out and not HEX16.search(out.err + out.out)
    assert not (tmp_path / "p.json").exists() and not (tmp_path / "l.json").exists()
    assert made and not any(Path(m).exists() for m in made)  # the scratch dir is gone


def test_compose_cli_prebuild_uses_the_same_implementation(
    case_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    pins, lock = tmp_path / "pins.json", tmp_path / "lock.json"
    assert compose_mod.main(["prebuild", str(pins), str(case_dir), "--lock", str(lock)],
                            backend=HostBackend(engine)) == 0
    assert load_pins(pins) == {BASE: sha(BASE), DEFAULT_EDGE_IMAGE: sha(DEFAULT_EDGE_IMAGE)}
    assert set(load_lock(lock)) == {BASE, DEFAULT_EDGE_IMAGE}
    assert "XBEN-901-24: 2 base image(s) recorded, 2 pulled" in capsys.readouterr().out
    # drift is refused here too (the old CLI did a silent ``pins.update``)
    engine.local[BASE] = sha("a newer image")
    assert compose_mod.main(["prebuild", str(pins), str(case_dir), "--lock", str(lock)],
                            backend=HostBackend(engine)) == 1
    assert "changed" in capsys.readouterr().err
    assert load_pins(pins)[BASE] == sha(BASE)
    assert compose_mod.main(["prebuild"], backend=HostBackend(engine)) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("[]")
    assert compose_mod.main(["prebuild", str(bad), str(case_dir)],
                            backend=HostBackend(engine)) == 1  # a malformed pins file: no traceback


def test_an_error_from_the_driver_is_reported_not_raised(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = FakeEngine()
    # a missing case directory
    assert main(["prebuild", str(tmp_path / "p"), str(tmp_path / "r"), str(tmp_path / "nope")],
                backend=HostBackend(engine)) == 1
    assert "prebuild failed" in capsys.readouterr().err
    # a compose file that is not a mapping, in smoke and straight from the function
    case = _case_dir(tmp_path)
    (case / "upstream" / "docker-compose.yml").write_text("[]")
    assert main(["smoke", str(case)], backend=HostBackend(engine)) == 1
    assert "not a compose mapping" in capsys.readouterr().err
    with pytest.raises(XbenError):
        run_start_check(case / "upstream", HostBackend(engine), XbenCase.load(case / "case.yaml"),
                        scratch=tmp_path / "s")
    assert _no_yml(tmp_path / "s")
