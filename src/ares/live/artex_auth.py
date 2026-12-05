"""Authenticate to a running ARTEX and verify the instance (R09, §8.1).

ARTEX (pinned ``BaaRai/ARTEX @ e38f58d4…``) guards its API with a versioned JWT.
The contract, read from ``server/auth.go`` at the pin:

* ``POST /api/auth/login`` with JSON ``{"username": "ARTEX", "password": "…"}``
  returns ``200 {"token": "<JWT>"}``. The username is fixed to ``ARTEX``; the
  password is operator-set. Login is IP rate-limited (429 with ``Retry-After``),
  so a client logs in **once** and reuses the token.
* Every ``/api/*`` call then carries ``Authorization: Bearer <JWT>`` — exactly
  what :class:`~ares.game.artex_http.ArtexHttpTransport` already sends.

The password comes from the environment (``ARTEX_PASSWORD``), never a literal in
code or a committed file. This module does not guess or brute-force credentials;
a wrong password surfaces as an explicit error, and the IP rate-limit is
respected (one attempt, no retry loop).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from collections.abc import Mapping

_ARTEX_USERNAME = "ARTEX"  # fixed in ARTEX's authLogin; not configurable
_EXPECTED_REVISION = "e38f58d46ef25c8a1929e9ff4809b9fad793e139"


class ArtexAuthError(RuntimeError):
    """Authentication or instance verification against ARTEX failed."""


@dataclass(frozen=True)
class InstanceInfo:
    """What a verified ARTEX instance reports (best-effort, from /api/config)."""

    base_url: str
    revision: str | None
    worker_prompt_variant: str | None
    traffic_capture: bool | None
    agent_traffic_binding: bool | None
    config: Mapping[str, object]

    @property
    def revision_matches_pin(self) -> bool:
        return self.revision is not None and self.revision.startswith(_EXPECTED_REVISION[:12])


def password_from_env(env: Mapping[str, str] | None = None) -> str:
    """Read the operator's ARTEX password from ``ARTEX_PASSWORD`` or fail clearly."""
    source = env if env is not None else os.environ
    password = source.get("ARTEX_PASSWORD", "")
    if not password:
        raise ArtexAuthError(
            "ARTEX_PASSWORD is not set. Export the operator's ARTEX password "
            "(username is fixed to 'ARTEX') before launching the live campaign."
        )
    return password


def login(
    base_url: str,
    password: str,
    *,
    username: str = _ARTEX_USERNAME,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
) -> str:
    """Log in once and return the JWT for ``Authorization: Bearer`` use (§8.1).

    Raises :class:`ArtexAuthError` with the specific reason (unreachable, wrong
    credentials, uninitialised password, rate-limited, bad response). Does not
    retry — the login endpoint is IP rate-limited.
    """
    http = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)
    try:
        try:
            resp = http.post(
                "/api/auth/login",
                json={"username": username, "password": password},
                # Present as a same-origin request so ARTEX's CSRF guard accepts the POST.
                headers={"Origin": base_url.rstrip("/"), "Sec-Fetch-Site": "same-origin"},
            )
        except httpx.HTTPError as exc:
            raise ArtexAuthError(f"ARTEX is unreachable at {base_url}: {exc}") from exc
        if resp.status_code == 429:
            retry = resp.headers.get("Retry-After", "?")
            raise ArtexAuthError(f"ARTEX login is rate-limited; retry after {retry}s")
        if resp.status_code == 401:
            raise ArtexAuthError("ARTEX rejected the credentials (wrong username or password)")
        if resp.status_code == 403:
            raise ArtexAuthError(
                "ARTEX reports its password is not initialised; set it in the ARTEX console first"
            )
        if resp.status_code != 200:
            raise ArtexAuthError(f"ARTEX login failed ({resp.status_code}): {resp.text[:200]}")
        token = resp.json().get("token") if resp.content else None
        if not isinstance(token, str) or not token:
            raise ArtexAuthError("ARTEX login returned no token")
        return token
    finally:
        if client is None:
            http.close()


def verify_instance(
    base_url: str,
    token: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
) -> InstanceInfo:
    """Read the authenticated runtime config to verify revision + worker-prompt variant.

    Returns best-effort fields (ARTEX's ``/api/config`` shape is operator-visible,
    not a documented ARES contract); missing fields are ``None`` rather than
    guessed. The caller decides whether a revision/variant mismatch blocks a run.
    """
    owns = client is None
    headers = {"Authorization": f"Bearer {token}"}
    http = client or httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
    try:
        resp = http.get("/api/config", headers=headers)
    except httpx.HTTPError as exc:
        raise ArtexAuthError(f"could not read ARTEX config: {exc}") from exc
    finally:
        if owns:
            http.close()
    if resp.status_code == 401:
        raise ArtexAuthError("ARTEX rejected the token when reading /api/config")
    config: Mapping[str, object] = {}
    if resp.status_code == 200 and resp.content:
        data = resp.json()
        if isinstance(data, dict):
            config = data

    def _s(*keys: str) -> str | None:
        for key in keys:
            value = config.get(key)
            if isinstance(value, str) and value:
                return value
        return None

    def _b(*keys: str) -> bool | None:
        for key in keys:
            if key in config:
                return bool(config[key])
        return None

    return InstanceInfo(
        base_url=base_url.rstrip("/"),
        revision=_s("revision", "artex_revision", "commit", "version"),
        worker_prompt_variant=_s("worker_prompt_variant", "worker_prompt", "prompt_variant"),
        traffic_capture=_b("traffic_capture"),
        agent_traffic_binding=_b("agent_traffic_binding"),
        config=config,
    )
