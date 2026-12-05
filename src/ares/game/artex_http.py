"""The concrete pinned-ARTEX HTTP transport (handoff R03, §8.1).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

This is the real :class:`~ares.game.artex_adapter.ArtexTransport` implementation:
an httpx client that speaks ARTEX's native HTTP API at the pinned revision
(`BaaRai/ARTEX @ e38f58d4`, ADR 0022). ARTEX stays its own AGPL service; this
only makes requests to it. Each method maps to a route **verified at the pin** in
the handoff §8.1 table — this module never builds a path from model-provided
input, so a confused planner cannot steer it at an arbitrary endpoint.

STATUS: this transport is **not yet verified against a live ARTEX instance** — no
ARTEX server is reachable from the build environment. It is covered by contract
tests against a stub httpx transport (request shape / status handling), not an
end-to-end connection. The live link (auth, real capture/binding on, the
dedicated authorized instance) is controller/operator provisioning work.

There is no single documented endpoint that returns the instance's *effective*
config (some of it is DB-level on the ARTEX host), so :meth:`get_config` returns
the operator-verified snapshot supplied at construction rather than inventing a
GET. The adapter records that snapshot as the observed runtime config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from ares.game.artex_adapter import PostAck

if TYPE_CHECKING:
    from collections.abc import Mapping


class ArtexHttpTransport:
    """An httpx-backed client for the pinned ARTEX API (§8.1)."""

    def __init__(
        self,
        base_url: str,
        *,
        auth_token: str | None = None,
        config_snapshot: Mapping[str, object] | None = None,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._config = dict(config_snapshot or {})
        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        # `client` is injectable so tests can drive a stub transport; in
        # production it is a plain httpx.Client bound to the ARTEX base URL.
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ArtexHttpTransport:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _json(resp: httpx.Response) -> Mapping[str, object]:
        resp.raise_for_status()
        if not resp.content:
            return {}
        data = resp.json()
        return data if isinstance(data, dict) else {"data": data}

    @staticmethod
    def _ack(resp: httpx.Response) -> PostAck:
        # A POST's status is meaningful (202 accepted ≠ 200 reuse), so do NOT
        # raise on a non-2xx that the adapter interprets; surface 4xx/5xx raw.
        body: dict[str, object] = {}
        if resp.content:
            try:
                parsed = resp.json()
                body = parsed if isinstance(parsed, dict) else {"data": parsed}
            except ValueError:
                body = {}
        return PostAck(status=resp.status_code, body=body)

    # -- config ------------------------------------------------------------
    def get_config(self) -> Mapping[str, object]:
        """The operator-verified effective-config snapshot (no documented GET)."""
        return self._config

    # -- lifecycle ---------------------------------------------------------
    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        return self._json(self._client.post("/api/tasks", json=dict(payload)))

    def add_task_scope(
        self, task_id: str, kind: str, value: str, reason: str
    ) -> Mapping[str, object]:
        """Authorize worker egress to a target (POST /api/tasks/{id}/scope, §8.1).

        Required under ``ARTEX_SANDBOX=required``: the sandbox proxy denies egress
        to any host without an operator-approved scope entry. ``kind`` is ``cidr``
        for a literal IP (value like ``172.17.0.1/32``) or ``domain`` for a name.
        """
        return self._json(self._client.post(
            f"/api/tasks/{task_id}/scope",
            json={"kind": kind, "value": value, "reason": reason},
        ))

    def get_task(self, task_id: str) -> Mapping[str, object]:
        return self._json(self._client.get(f"/api/tasks/{task_id}"))

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        return self._json(
            self._client.post(f"/api/tasks/{task_id}/control", json={"action": action})
        )

    # -- imports -----------------------------------------------------------
    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        return self._json(
            self._client.get("/api/exploration/activity", params={"task": task_id, "since": since})
        )

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return self._json(
            self._client.get(
                "/api/exploration/findings",
                params={"task_id": task_id, "page": page, "limit": limit},
            )
        )

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        return self._json(self._client.get(f"/api/exploration/findings/{finding_id}"))

    def get_report(self, task_id: str) -> bytes:
        resp = self._client.get("/api/report", params={"task": task_id})
        resp.raise_for_status()
        return resp.content

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return self._json(self._client.get(f"/api/exploration/findings/{finding_id}/traffic"))

    # -- steering / retests ------------------------------------------------
    def post_chat(self, task_id: str, message: str) -> PostAck:
        return self._ack(
            self._client.post("/api/chat", params={"task": task_id}, json={"message": message})
        )

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        return self._json(self._client.get(f"/api/tasks/{task_id}/chat/status"))

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return self._ack(
            self._client.post(
                f"/api/exploration/findings/{finding_id}/retests", json={"notes": notes}
            )
        )

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return self._json(self._client.get(f"/api/exploration/findings/{finding_id}/retests"))

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        return self._json(self._client.post(f"/api/conversations/{conversation_id}/stop"))
