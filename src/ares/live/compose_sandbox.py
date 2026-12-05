"""A concrete Docker-Compose :class:`~ares.game.challenge.SandboxBuilder` (R09, §11.1).

The review-first challenge controller (R07) hands this a candidate **source tree**
— Blue's patched ClassMate app, materialised on the accepted parent by the git
layer — and expects it **built and served** so ARTEX can challenge the real,
running candidate. This builder does exactly that with Docker Compose:

* it renders a per-candidate compose (Postgres + the backend built from the
  candidate's ``backend/`` via its own Dockerfile) bound to a free loopback port,
  under the demo ``mock`` profile so no real SMTP/payment secrets are needed;
* ``up -d --build`` rebuilds from the patched source; a failed build keeps its
  real diagnostics and tears the partial stack down (never a fake "ok");
* it waits for the API to actually answer HTTP, then runs an optional seed so the
  challenge has valid accounts/data;
* ``teardown`` removes the stack and its volume.

Everything runs through a fixed-argv command runner (no shell), injectable so the
unit tests drive it without Docker. Secrets never live here: the demo env is
non-secret mock values, and anything else comes from an operator env file on disk.
"""

from __future__ import annotations

import hashlib
import socket
import subprocess  # noqa: S404 - fixed `docker compose` argv, never a shell
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from ares.game.challenge import RawBuild

if TYPE_CHECKING:
    from collections.abc import Callable

    Runner = Callable[[list[str], "Path | None", float], "CommandResult"]
    HealthProbe = Callable[[str], bool]
    Seeder = Callable[[str], None]


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def _default_runner(argv: list[str], cwd: Path | None, timeout: float) -> CommandResult:
    done = subprocess.run(  # noqa: S603 - fixed docker argv, no shell
        argv, cwd=cwd, capture_output=True, text=True, check=False, timeout=timeout,
    )
    return CommandResult(done.returncode, done.stdout, done.stderr)


def _free_port(preferred: int) -> int:
    """Return ``preferred`` if free on loopback, else an OS-assigned free port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as auto:
        auto.bind(("127.0.0.1", 0))
        return int(auto.getsockname()[1])


@dataclass(frozen=True)
class ComposeSandboxConfig:
    """How to build and serve a ClassMate candidate (§11.1)."""

    # Non-secret demo env for the `mock` profile; the app boots without real
    # SMTP/payment/JWT secrets. Overridable via `extra_env`.
    db_password: str = "classmate-demo-db"  # noqa: S105 - local demo DB only
    # jjwt 0.12 base64-DECODES this secret to the HMAC key, so it must be valid
    # standard base64 (no '-'/'_') decoding to >=256 bits for HS256 — otherwise
    # token signing on verify/login 500s with "Illegal base64 character".
    jwt_secret: str = (  # local demo only; valid base64, 55 bytes decoded
        "YXJlcy1saXZlLWRlbW8taHMyNTYtc2lnbmluZy1rZXktbm90LWZvci1wcm9kdWN0aW9uLS00OGI="  # noqa: S105
    )
    api_container_port: int = 8080
    host_port_preferred: int = 18120
    mail_http_port_preferred: int = 18125  # Mailpit HTTP API, published on loopback
    # Reachability (proven by BENCH-006): the candidate is PUBLISHED on all host
    # interfaces, ARES health-probes it on loopback, and ARTEX's worker/proxy
    # containers reach it via the docker0 bridge gateway (172.17.0.1), which must
    # be in the task scope. So ARTEX attacks http://{artex_host}:{port}, not 127.0.0.1.
    publish_host: str = "0.0.0.0"  # noqa: S104 - local demo; reachable from ARTEX containers
    artex_host: str = "172.17.0.1"  # docker0 gateway = the host, from a worker container
    health_host: str = "127.0.0.1"
    build_timeout_s: float = 1200.0
    up_timeout_s: float = 300.0
    health_timeout_s: float = 240.0
    health_path: str = "/api/health"
    project_prefix: str = "ares-cand"
    extra_env: dict[str, str] = field(default_factory=dict)


def render_candidate_compose(
    source: Path, *, port: int, mail_http_port: int, config: ComposeSandboxConfig
) -> str:
    """Render a build-based compose for one candidate (Postgres + patched backend).

    The backend build context is the candidate's ``backend/`` (absolute), so the
    patched source is what gets compiled — never a prebuilt or gold image.

    A **Mailpit** service is included so the app's email-OTP signup flow actually
    works in the sandbox: the backend sends OTP mail to ``mailpit:1025`` and Mailpit
    captures it, and its HTTP API (published on the host at ``mail_http_port``) lets
    the user-provisioner read the OTP back to complete verification. Without it,
    signup 500s (``MailConnectException``) and no account — hence no authenticated
    attack surface — is ever reachable.
    """
    backend = (source / "backend").resolve().as_posix()
    env_lines = {
        "SPRING_PROFILES_ACTIVE": "mock",
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://postgres:5432/classmate_dev",
        "SPRING_DATASOURCE_USERNAME": "postgres",
        "SPRING_DATASOURCE_PASSWORD": config.db_password,
        "SPRING_JPA_HIBERNATE_DDL_AUTO": "update",
        "JWT_SECRET": config.jwt_secret,
        # Route OTP mail to the in-stack Mailpit (plain SMTP, no auth/TLS).
        "SMTP_HOST": "mailpit", "SMTP_PORT": "1025",
        "SMTP_USER": "", "SMTP_PASS": "",
        "SPRING_MAIL_PROPERTIES_MAIL_SMTP_AUTH": "false",
        "SPRING_MAIL_PROPERTIES_MAIL_SMTP_STARTTLS_ENABLE": "false",
        "EMAIL_FROM": "noreply@example.com",
        "APP_CORS_ALLOWED_ORIGINS": "http://localhost:3000",
        "APP_COOKIE_SAME_SITE": "Lax", "APP_COOKIE_SECURE": "false",
        "ADMIN_API_TOKEN": "demo-unused-admin-token",
        "AUTH_RATELIMIT_ENABLED": "false",
        **config.extra_env,
    }
    env_block = "\n".join(f"      {k}: {_yaml_scalar(v)}" for k, v in env_lines.items())
    return (
        "services:\n"
        "  postgres:\n"
        "    image: postgres:16-alpine\n"
        "    environment:\n"
        "      POSTGRES_USER: postgres\n"
        f"      POSTGRES_PASSWORD: {_yaml_scalar(config.db_password)}\n"
        "      POSTGRES_DB: classmate_dev\n"
        "    healthcheck:\n"
        '      test: ["CMD-SHELL", "pg_isready -U postgres -d classmate_dev"]\n'
        "      interval: 3s\n      timeout: 3s\n      retries: 40\n"
        "  mailpit:\n"
        "    image: axllent/mailpit:latest\n"
        "    environment:\n"
        "      MP_SMTP_AUTH_ACCEPT_ANY: \"true\"\n"
        "      MP_SMTP_AUTH_ALLOW_INSECURE: \"true\"\n"
        "    ports:\n"
        f'      - "{config.health_host}:{mail_http_port}:8025"\n'
        "  backend:\n"
        f"    build: {_yaml_scalar(backend)}\n"
        "    depends_on:\n"
        "      postgres:\n"
        "        condition: service_healthy\n"
        "      mailpit:\n"
        "        condition: service_started\n"
        "    environment:\n"
        f"{env_block}\n"
        "    ports:\n"
        f'      - "{config.publish_host}:{port}:{config.api_container_port}"\n'
    )


def _yaml_scalar(value: str) -> str:
    # Quote every scalar so URLs/secrets with : or / never confuse the parser.
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _http_up(base_url: str) -> bool:
    """True once the API answers HTTP at all (any status = the server is serving)."""
    try:
        httpx.get(base_url, timeout=3.0)
    except httpx.HTTPError:
        return False
    return True


class ComposeSandbox:
    """Builds and serves a ClassMate candidate with Docker Compose (R07 SandboxBuilder)."""

    def __init__(
        self,
        config: ComposeSandboxConfig | None = None,
        *,
        runner: Runner | None = None,
        health_probe: HealthProbe | None = None,
        seeder: Seeder | None = None,
        sleep: Callable[[float], None] = time.sleep,
        compose_argv: tuple[str, ...] = ("docker", "compose"),
    ) -> None:
        self._cfg = config or ComposeSandboxConfig()
        self._run = runner or _default_runner
        self._up = health_probe or _http_up
        self._seed = seeder
        self._sleep = sleep
        self._compose = list(compose_argv)
        # base_url -> (project, compose_file) so teardown acts on the right stack.
        self._stacks: dict[str, tuple[str, Path]] = {}
        # base_url -> host URL of that stack's Mailpit HTTP API (for OTP read-back).
        self._mail: dict[str, str] = {}

    def mail_url(self, base_url: str) -> str | None:
        """The host URL of the Mailpit HTTP API for a served candidate, if any."""
        return self._mail.get(base_url)

    def build_and_serve(
        self, source: Path, *, candidate_id: str, source_commit: str
    ) -> RawBuild:
        project = self._project(candidate_id)
        port = _free_port(self._cfg.host_port_preferred)
        mail_http_port = _free_port(self._cfg.mail_http_port_preferred)
        # base_url is the ARTEX-facing address (docker0 gateway); health/seed use the
        # host loopback. The candidate is published on all interfaces so both resolve.
        base_url = f"http://{self._cfg.artex_host}:{port}"
        host_url = f"http://{self._cfg.health_host}:{port}"
        mail_url = f"http://{self._cfg.health_host}:{mail_http_port}"
        compose_file = Path(tempfile.gettempdir()) / f"{project}.compose.yml"
        compose_file.write_text(
            render_candidate_compose(
                source, port=port, mail_http_port=mail_http_port, config=self._cfg),
            encoding="utf-8",
        )
        log: list[str] = [f"compose file: {compose_file}",
                          f"artex_url: {base_url}", f"host_url: {host_url}",
                          f"mail_url: {mail_url}"]

        up = self._run(
            [*self._compose, "-p", project, "-f", str(compose_file),
             "up", "-d", "--build"],
            source, self._cfg.build_timeout_s,
        )
        log += ["$ docker compose up -d --build", up.stdout, up.stderr]
        if not up.ok:
            self._compose_down(project, compose_file)
            return RawBuild(
                ok=False, base_url=None, diagnostics=_tail(up.stderr or up.stdout),
                log="\n".join(log).encode("utf-8"),
            )

        if not self._await_health(host_url, log):
            self._compose_down(project, compose_file)
            return RawBuild(
                ok=False, base_url=None,
                diagnostics="candidate built but the API never became reachable",
                log="\n".join(log).encode("utf-8"),
            )

        if self._seed is not None:
            try:
                self._seed(host_url)
                log.append("seed: ok")
            except Exception as exc:  # noqa: BLE001 - a seed failure is a real build failure
                self._compose_down(project, compose_file)
                return RawBuild(
                    ok=False, base_url=None,
                    diagnostics=f"seed failed: {type(exc).__name__}: {exc}",
                    log="\n".join(log).encode("utf-8"),
                )

        self._stacks[base_url] = (project, compose_file)
        self._mail[base_url] = mail_url
        return RawBuild(
            ok=True, base_url=base_url, image_id=f"{project}-backend",
            config_id=source_commit[:12], diagnostics="built, served and seeded",
            log="\n".join(log).encode("utf-8"),
        )

    def teardown(self, base_url: str) -> None:
        self._mail.pop(base_url, None)
        stack = self._stacks.pop(base_url, None)
        if stack is None:
            return
        project, compose_file = stack
        self._compose_down(project, compose_file)

    # -- internals ---------------------------------------------------------
    def _await_health(self, base_url: str, log: list[str]) -> bool:
        deadline = time.monotonic() + self._cfg.health_timeout_s
        probe = f"{base_url}{self._cfg.health_path}"
        while time.monotonic() < deadline:
            if self._up(probe) or self._up(base_url):
                log.append("health: reachable")
                return True
            self._sleep(2.0)
        log.append("health: timed out")
        return False

    def _compose_down(self, project: str, compose_file: Path) -> None:
        self._run(
            [*self._compose, "-p", project, "-f", str(compose_file), "down", "-v"],
            None, self._cfg.up_timeout_s,
        )

    def _project(self, candidate_id: str) -> str:
        slug = "".join(c for c in candidate_id.lower() if c.isalnum() or c == "-")[:24]
        digest = hashlib.sha256(candidate_id.encode("utf-8")).hexdigest()[:6]
        return f"{self._cfg.project_prefix}-{slug or 'x'}-{digest}"


def _tail(text: str, *, limit: int = 4000) -> str:
    text = text.strip()
    return text[-limit:] if len(text) > limit else text
