"""R09 live: the Docker-Compose sandbox builder (command construction + failure paths)."""

from __future__ import annotations

from pathlib import Path

from ares.live.compose_sandbox import (
    CommandResult,
    ComposeSandbox,
    ComposeSandboxConfig,
    render_candidate_compose,
)


class _FakeRunner:
    """Records argv and returns scripted results keyed by the compose subcommand."""

    def __init__(self, *, up_rc: int = 0, down_rc: int = 0) -> None:
        self.calls: list[list[str]] = []
        self._up_rc = up_rc
        self._down_rc = down_rc

    def __call__(self, argv: list[str], cwd: Path | None, timeout: float) -> CommandResult:
        self.calls.append(argv)
        if "up" in argv:
            return CommandResult(self._up_rc, "built\n", "" if self._up_rc == 0 else "build error")
        return CommandResult(self._down_rc, "", "")

    def ran(self, sub: str) -> bool:
        return any(sub in argv for argv in self.calls)


def _cfg(**over: object) -> ComposeSandboxConfig:
    base: dict[str, object] = {"health_timeout_s": 5.0}
    base.update(over)
    return ComposeSandboxConfig(**base)  # type: ignore[arg-type]


def test_render_compose_builds_from_candidate_and_binds_loopback(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    text = render_candidate_compose(tmp_path, port=18155, mail_http_port=18156, config=_cfg())
    assert "build:" in text and "/backend" in text
    assert '"0.0.0.0:18155:8080"' in text
    assert 'SPRING_PROFILES_ACTIVE: "mock"' in text  # boots without real secrets
    assert "AUTH_RATELIMIT_ENABLED" in text
    # Mailpit is wired so the OTP signup flow works in the sandbox.
    assert "axllent/mailpit" in text
    assert 'SMTP_HOST: "mailpit"' in text
    assert '"127.0.0.1:18156:8025"' in text


def test_successful_build_serves_and_is_torn_down(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    runner = _FakeRunner(up_rc=0)
    sandbox = ComposeSandbox(_cfg(), runner=runner, health_probe=lambda url: True,
                             sleep=lambda _s: None)
    build = sandbox.build_and_serve(tmp_path, candidate_id="cand-abc-123", source_commit="d" * 40)
    assert build.ok is True
    assert build.base_url is not None and build.base_url.startswith("http://172.17.0.1:")
    assert runner.ran("up") and ["docker", "compose"] == runner.calls[0][:2]
    assert "--build" in runner.calls[0]
    # teardown removes the stack it tracked.
    sandbox.teardown(build.base_url)
    assert runner.ran("down")


def test_build_failure_keeps_diagnostics_and_tears_down_the_partial_stack(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    runner = _FakeRunner(up_rc=1)
    sandbox = ComposeSandbox(_cfg(), runner=runner, health_probe=lambda url: True,
                             sleep=lambda _s: None)
    build = sandbox.build_and_serve(tmp_path, candidate_id="cand-x", source_commit="e" * 40)
    assert build.ok is False
    assert build.base_url is None
    assert "build error" in build.diagnostics
    assert runner.ran("down")  # never leave a half-built stack running


def test_unreachable_api_fails_the_build(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    runner = _FakeRunner(up_rc=0)
    sandbox = ComposeSandbox(_cfg(health_timeout_s=0.0), runner=runner,
                             health_probe=lambda url: False, sleep=lambda _s: None)
    build = sandbox.build_and_serve(tmp_path, candidate_id="cand-y", source_commit="f" * 40)
    assert build.ok is False
    assert "never became reachable" in build.diagnostics
    assert runner.ran("down")


def test_seed_failure_is_a_build_failure(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()

    def boom(base_url: str) -> None:
        raise RuntimeError("seed sql failed")

    runner = _FakeRunner(up_rc=0)
    sandbox = ComposeSandbox(_cfg(), runner=runner, health_probe=lambda url: True,
                             seeder=boom, sleep=lambda _s: None)
    build = sandbox.build_and_serve(tmp_path, candidate_id="cand-z", source_commit="a" * 40)
    assert build.ok is False
    assert "seed failed" in build.diagnostics
    assert runner.ran("down")
