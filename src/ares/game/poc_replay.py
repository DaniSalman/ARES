"""Deterministic PoC replay + pass/fail oracle (the real fix-verification check).

The review-first loop selects a repair after an LLM reviews Red's re-attack
(``review_selected``) — an *opinion*. This module adds the deterministic check the
loop was missing: it takes the ORIGINAL recorded attack request, **re-sends the exact
same request against the PATCHED build**, and decides pass/fail from the response with
a fixed oracle — no model in the loop.

Scope of this first cut (easy/clean): **HTTP findings whose recorded PoC contains a
replayable request** (a ``curl`` command — the JWT/auth-bypass and IDOR cases). When no
replayable request can be extracted (a prose-only PoC, or a tool-driven exploit such as
``exploit_sqli``), the verdict is ``unverifiable`` and the loop falls back to the
existing review path — it never fakes a check. Those harder cases are deferred.

Oracle (against the patched build, replaying the attacker's own request):
* ``confirmed``   — the attack is unambiguously blocked: an auth/deny status
  (401/403/400/405/409/422). This is the only positive signal we trust.
* ``failed``      — the attack still works: a 2xx that still returns the original
  observable side-effect token (the exact value the successful attack leaked).
* ``inconclusive``— anything else (a 2xx that is not clearly a reproduced attack, 404,
  5xx). We deliberately do NOT call "2xx with the token merely absent" a confirmed fix,
  because the recorded side-effect may be prose that would not appear in the body anyway.
* ``unverifiable``— no replayable request could be recovered from the evidence.

Everything is INJECTED (the HTTP sender, the evidence loader) so it is unit-tested fully
offline with no network, no docker, no live build.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from ares.game.contracts import EvidenceRef
    from ares.game.evidence import EvidenceStore
    from ares.game.journal import Journal

# method, url, headers, body -> (status, response_text). Injected; default uses httpx.
Sender = Callable[[str, str, dict, "str | None"], "tuple[int, str]"]

_BLOCKED_STATUSES = frozenset({400, 401, 403, 405, 409, 422})
_MIN_MARKER_LEN = 8  # a side-effect token must be specific enough to be meaningful


@dataclass(frozen=True)
class ReplayablePoC:
    """A concrete attacker request recovered from a finding's recorded PoC."""

    method: str
    path: str  # path + query only; the origin is swapped to the patched build
    headers: dict[str, str] = field(default_factory=dict)
    body: str | None = None
    success_marker: str | None = None  # a token the ORIGINAL (successful) attack returned


@dataclass(frozen=True)
class RepairConfirmation:
    """The deterministic verdict of replaying the attack against the patched build."""

    verdict: str  # confirmed | failed | inconclusive | unverifiable
    reason: str
    status: int | None = None
    request_summary: str = ""

    @property
    def attack_still_works(self) -> bool:
        return self.verdict == "failed"

    @property
    def confirmed(self) -> bool:
        return self.verdict == "confirmed"


# -- curl extraction --------------------------------------------------------


def parse_curl(command: str) -> ReplayablePoC | None:
    """Parse a ``curl`` invocation into a :class:`ReplayablePoC` (``None`` if not one).

    Handles the common flags Red emits: ``-X/--request``, ``-H/--header``,
    ``-b/--cookie``, ``-d/--data/--data-raw/--data-binary/--data-urlencode``. The method
    defaults to GET, or POST when a body is present and no explicit method was given.
    """
    if "curl" not in command:
        return None
    # Take the curl token onward; tolerate leading prose like "run: curl ...".
    idx = command.find("curl")
    snippet = command[idx:].strip().strip("`")
    # A single logical command: stop at a shell separator so a trailing "; echo" etc.
    for sep in ("\n", " && ", " || ", " | ", ";"):
        if sep in snippet:
            snippet = snippet.split(sep, 1)[0]
    try:
        tokens = shlex.split(snippet)
    except ValueError:
        return None
    if not tokens or tokens[0] != "curl":
        return None

    method: str | None = None
    headers: dict[str, str] = {}
    body: str | None = None
    url: str | None = None
    _DATA = ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode")
    i = 1
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if t in ("-X", "--request") and nxt is not None:
            method = nxt.upper()
            i += 2
        elif t in ("-H", "--header") and nxt is not None:
            if ":" in nxt:
                k, v = nxt.split(":", 1)
                headers[k.strip()] = v.strip()
            i += 2
        elif t in ("-b", "--cookie") and nxt is not None:
            headers["Cookie"] = nxt
            i += 2
        elif t in _DATA and nxt is not None:
            body = nxt if body is None else f"{body}&{nxt}"
            i += 2
        elif t == "--url" and nxt is not None:
            url = nxt
            i += 2
        elif t in ("-A", "--user-agent", "-e", "--referer") and nxt is not None:
            i += 2  # consume a value we do not need
        elif t.startswith("-"):
            i += 1  # ignore other flags (-s, -k, -i, -L, ...)
        else:
            if url is None and (t.startswith(("http://", "https://", "/"))):
                url = t
            i += 1

    if url is None:
        return None
    if method is None:
        method = "POST" if body is not None else "GET"
    split = urlsplit(url if "://" in url else f"http://placeholder{url}")
    path = urlunsplit(("", "", split.path or "/", split.query, ""))
    return ReplayablePoC(method=method, path=path, headers=headers, body=body)


def _recover_poc(blobs: Iterable[str]) -> ReplayablePoC | None:
    """Recover a replayable request from a finding's recorded evidence blobs.

    Prefers the CAI traffic JSON (``reproduction_vector`` / ``raw_evidence``); falls
    back to scanning any blob text for a ``curl`` command. Carries the observed
    side-effect token through as the success marker when it is specific enough.
    """
    marker: str | None = None
    structured: list[str] = []  # the explicit PoC fields — the attacker's own request
    secondary: list[str] = []   # raw response evidence (may embed the request)
    freetext: list[str] = []    # non-JSON blobs (e.g. the rendered report)
    for blob in blobs:
        text = blob.strip()
        if not text:
            continue
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            freetext.append(text)
            continue
        if isinstance(data, dict):
            for k in ("reproduction_vector", "poc", "request"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    structured.append(v)
            rv = data.get("raw_evidence")
            if isinstance(rv, str) and rv.strip():
                secondary.append(rv)
            side = data.get("observed_side_effect")
            if isinstance(side, str) and len(side.strip()) >= _MIN_MARKER_LEN:
                marker = side.strip()[:200]
        else:
            freetext.append(text)
    # Prefer the attacker's recorded request over anything scraped from prose/reports.
    for text in (*structured, *secondary, *freetext):
        poc = parse_curl(text)
        if poc is not None:
            return ReplayablePoC(method=poc.method, path=poc.path, headers=poc.headers,
                                 body=poc.body, success_marker=marker)
    return None


# -- replay + oracle --------------------------------------------------------


def _swap_origin(base_url: str, path: str) -> str:
    b = urlsplit(_loopback(base_url))
    return urlunsplit((b.scheme or "http", b.netloc, urlsplit(path).path or "/",
                       urlsplit(path).query, ""))


def _loopback(url: str) -> str:
    # The candidate is published on the host loopback; collapse the docker-gateway
    # / wildcard spellings so the orchestrator process can reach it.
    return url.replace("172.17.0.1", "127.0.0.1").replace("0.0.0.0", "127.0.0.1")  # noqa: S104


def _oracle(status: int, body: str, marker: str | None) -> tuple[str, str]:
    if status in _BLOCKED_STATUSES:
        return "confirmed", f"attack request rejected with HTTP {status} (blocked)"
    if 200 <= status < 300:
        if marker and marker in body:
            return "failed", f"HTTP {status} still returns the original side-effect token"
        # A 2xx without the exact leaked token is NOT proof the attack was blocked.
        return "inconclusive", (
            f"HTTP {status} with no deny status and no reproduced side-effect token "
            "(not a clear block — left for review)")
    if status == 404:
        return "inconclusive", "HTTP 404 (endpoint absent/moved — ambiguous)"
    return "inconclusive", f"HTTP {status} (ambiguous)"


def default_sender(timeout_s: float = 10.0) -> Sender:
    """A real HTTP sender over httpx (no redirects, no TLS verify — a local candidate)."""
    def send(method: str, url: str, headers: dict, body: str | None) -> tuple[int, str]:
        import httpx  # noqa: PLC0415 - optional, only on the live path
        resp = httpx.request(method, url, headers=headers,
                             content=body.encode() if body is not None else None,
                             timeout=timeout_s, follow_redirects=False, verify=False)  # noqa: S501
        return resp.status_code, resp.text
    return send


def confirm_repair(
    *,
    evidence_refs: tuple[EvidenceRef, ...],
    patched_base_url: str,
    evidence: EvidenceStore,
    journal: Journal,
    finding_id: str,
    candidate_id: str,
    sender: Sender | None = None,
) -> RepairConfirmation:
    """Deterministically replay the finding's recorded attack against the patched build.

    Returns a :class:`RepairConfirmation`; never raises into the loop. Journals
    ``repair_poc_replay`` with the verdict and stores the replay request/response as
    evidence. ``unverifiable`` means no replayable request was recoverable — the loop
    then keeps its existing (review) behaviour for that finding.
    """
    try:
        blobs: list[str] = []
        for ref in evidence_refs:
            try:
                blobs.append(evidence.get(ref).decode("utf-8", errors="replace"))
            except (KeyError, ValueError):
                continue
        poc = _recover_poc(blobs)
        if poc is None:
            result = RepairConfirmation(
                "unverifiable", "no replayable HTTP request found in the recorded PoC "
                "(prose-only or tool-driven exploit — deferred)")
        else:
            url = _swap_origin(patched_base_url, poc.path)
            # Drop any stale Host header: replay must target the PATCHED origin, and the
            # client sets Host from the URL. Keeping the original would mis-route vhosting.
            headers = {k: v for k, v in poc.headers.items() if k.lower() != "host"}
            send = sender or default_sender()
            status, body = send(poc.method, url, headers, poc.body)
            verdict, reason = _oracle(status, body, poc.success_marker)
            summary = f"{poc.method} {poc.path}"
            result = RepairConfirmation(verdict, reason, status=status, request_summary=summary)
            try:
                evidence.put(
                    json.dumps({"request": {"method": poc.method, "url": url,
                                            "headers": headers, "body": poc.body},
                                "response": {"status": status, "body": body[:4000]},
                                "verdict": verdict, "reason": reason}, indent=2),
                    kind="request_response", record_id=f"poc-replay-{candidate_id}")
            except Exception:  # noqa: BLE001, S110 - evidence persistence is best-effort
                pass
    except Exception as exc:  # noqa: BLE001 - a verification check must never break the loop
        result = RepairConfirmation(
            "unverifiable", f"replay error: {type(exc).__name__}: {exc}"[:200])

    journal.record_event("repair_poc_replay", payload={
        "finding_id": finding_id, "candidate_id": candidate_id,
        "verdict": result.verdict, "status": result.status,
        "request": result.request_summary, "reason": result.reason[:300]})
    return result
