"""Operator-supplied, authorized test credentials for a live Red run.

An operator may hand the Red agent test accounts / a session cookie / a bearer token /
extra request headers for the IN-SCOPE target (the normal way to test authenticated
behaviour such as IDOR). This module holds the typed shape, its strict validation and the
redaction helper; it runs nothing and talks to no target.

Wire shape (``POST /api/run`` body ``auth``, every key optional)::

    {
      "accounts": [{"label": "alice", "username": "alice", "password": "..."}],
      "headers":  {"X-Api-Key": "..."},
      "cookie":   "session=abc123",
      "bearer":   "eyJ..."
    }

Safety rules enforced here:

* Validation errors NEVER echo a submitted value (only field names/limits), so a bad
  request cannot reflect a credential back.
* :class:`TargetAuth` and :class:`AuthAccount` hide every secret from ``repr`` (a stray log
  line, traceback or assertion diff cannot leak one).
* :class:`Redactor` replaces every secret value (and its JSON-escaped, URL-encoded and
  ``Basic`` base64 forms) with ``***`` in any text that is about to be surfaced.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import quote, quote_plus

if TYPE_CHECKING:
    from ares.findings import Finding
    from ares.red.engine import Step

REDACTED = "***"
#: The in-container env var the agent's tools read the full credential set from.
AUTH_ENV_VAR = "ARES_TARGET_AUTH_JSON"

MAX_ACCOUNTS = 10
MAX_HEADERS = 16
_MAX_LABEL = 40
_MAX_USERNAME = 128
_MAX_PASSWORD = 256
_MAX_TOKEN = 4096  # cookie / bearer / header value
_MAX_TOTAL_JSON = 32 * 1024
_MIN_DERIVED = 4  # shortest derived piece (cookie value, header token) worth redacting alone

_LABEL_RE = re.compile(rf"[A-Za-z0-9_.@+\- ]{{1,{_MAX_LABEL}}}")
_HEADER_NAME_RE = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_ALLOWED_KEYS = frozenset({"accounts", "headers", "cookie", "bearer"})
_ALLOWED_ACCOUNT_KEYS = frozenset({"label", "username", "password"})


class AuthError(ValueError):
    """The ``auth`` object is not the expected structure. The message never holds a value."""


@dataclass(frozen=True)
class AuthAccount:
    label: str
    username: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class TargetAuth:
    """Everything the operator authorized the agent to present to the target."""

    accounts: tuple[AuthAccount, ...] = ()
    headers: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    cookie: str | None = field(default=None, repr=False)
    bearer: str | None = field(default=None, repr=False)

    def __bool__(self) -> bool:
        return bool(self.accounts or self.headers or self.cookie or self.bearer)

    def labels(self) -> list[str]:
        return [a.label for a in self.accounts]

    def header_names(self) -> list[str]:
        return [name for name, _ in self.headers]

    def public(self) -> dict[str, object]:
        """What may be shown anywhere (API response, UI): labels and flags, no secrets."""
        return {
            "auth_provided": bool(self),
            "auth_accounts": self.labels(),
            "auth_headers": self.header_names(),
            "auth_cookie": self.cookie is not None,
            "auth_bearer": self.bearer is not None,
        }

    def to_env_json(self) -> str:
        """The full credential set, secrets included, as the JSON the container env carries."""
        data: dict[str, object] = {}
        if self.accounts:
            data["accounts"] = [
                {"label": a.label, "username": a.username, "password": a.password}
                for a in self.accounts
            ]
        if self.headers:
            data["headers"] = dict(self.headers)
        if self.cookie is not None:
            data["cookie"] = self.cookie
        if self.bearer is not None:
            data["bearer"] = self.bearer
        return json.dumps(data, separators=(",", ":"))

    def secret_values(self) -> tuple[str, ...]:
        """Every value that must never be surfaced (full values plus derived pieces)."""
        out: set[str] = set()
        for a in self.accounts:
            out.add(a.password)
            # An HTTP Basic header carries base64(user:password).
            raw = f"{a.username}:{a.password}".encode()
            b64 = base64.b64encode(raw).decode()
            out.update({b64, b64.rstrip("=")})
        for name, value in self.headers:
            out.add(value)
            parts = value.split()
            if len(parts) > 1 and len(parts[-1]) >= _MIN_DERIVED:
                out.add(parts[-1])  # the credential after a scheme ("Bearer <token>")
            if name.lower() == "cookie":
                out.update(_cookie_values(value))
        if self.cookie:
            out.add(self.cookie)
            out.update(_cookie_values(self.cookie))
        if self.bearer:
            out.add(self.bearer)
        return tuple(sorted(v for v in out if v))


def _cookie_values(cookie: str) -> set[str]:
    """The value of each ``name=value`` pair (the name is not secret, the value is)."""
    vals = (pair.strip().partition("=")[2] for pair in cookie.split(";"))
    return {v for v in vals if len(v) >= _MIN_DERIVED}


# --------------------------------------------------------------------------- #
# Validation (the wire object -> TargetAuth)
# --------------------------------------------------------------------------- #
def _text(value: object, what: str, limit: int, *, allow_newline: bool = False,
          allow_space: bool = True) -> str:
    if not isinstance(value, str) or not value:
        raise AuthError(f"{what} must be a non-empty string")
    if len(value) > limit:
        raise AuthError(f"{what} is too long (max {limit} characters)")
    bad = re.compile(r"[\x00]") if allow_newline else _CONTROL
    if bad.search(value) or (not allow_space and re.search(r"\s", value)):
        raise AuthError(f"{what} contains characters that are not allowed")
    return value


def parse_auth(raw: object) -> TargetAuth | None:
    """Validate the operator's ``auth`` object. ``None``/``{}`` mean "no credentials".

    Raises :class:`AuthError` (never echoing a value) for anything that is not the
    documented structure: unknown keys, wrong types, control characters, header-injection
    attempts (CR/LF), a ``Host`` header, duplicate labels or oversized content.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise AuthError("auth must be an object")
    if not raw:
        return None
    if not all(isinstance(k, str) for k in raw) or set(raw) - _ALLOWED_KEYS:
        raise AuthError("auth has unexpected fields (allowed: accounts, headers, cookie, bearer)")

    accounts: list[AuthAccount] = []
    raw_accounts = raw.get("accounts")
    if raw_accounts is not None:
        if not isinstance(raw_accounts, list):
            raise AuthError("auth.accounts must be a list")
        if len(raw_accounts) > MAX_ACCOUNTS:
            raise AuthError(f"auth.accounts has too many entries (max {MAX_ACCOUNTS})")
        for i, item in enumerate(raw_accounts):
            where = f"auth.accounts[{i}]"
            if not isinstance(item, dict):
                raise AuthError(f"{where} must be an object")
            if not all(isinstance(k, str) for k in item) or set(item) - _ALLOWED_ACCOUNT_KEYS:
                raise AuthError(f"{where} has unexpected fields (allowed: label, username, password)")
            username = _text(item.get("username"), f"{where}.username", _MAX_USERNAME)
            password = _text(item.get("password"), f"{where}.password", _MAX_PASSWORD,
                             allow_newline=True)
            label_raw = item.get("label")
            label = username if label_raw is None else label_raw
            label = _text(label, f"{where}.label", _MAX_LABEL)
            if not _LABEL_RE.fullmatch(label):
                raise AuthError(
                    f"{where}.label may only use letters, digits, space and _ . @ + - "
                    f"(set a label of up to {_MAX_LABEL} characters)")
            if any(a.label == label for a in accounts):
                raise AuthError(f"{where}.label duplicates an earlier account label")
            accounts.append(AuthAccount(label=label, username=username, password=password))

    headers: list[tuple[str, str]] = []
    raw_headers = raw.get("headers")
    if raw_headers is not None:
        if not isinstance(raw_headers, dict):
            raise AuthError("auth.headers must be an object of header name to value")
        if len(raw_headers) > MAX_HEADERS:
            raise AuthError(f"auth.headers has too many entries (max {MAX_HEADERS})")
        seen: set[str] = set()
        for name, value in raw_headers.items():
            if not isinstance(name, str) or not _HEADER_NAME_RE.fullmatch(name):
                raise AuthError("auth.headers has an invalid header name")
            if name.lower() == "host":
                raise AuthError("auth.headers must not set the Host header")
            if name.lower() in seen:
                raise AuthError("auth.headers has a duplicate header name")
            seen.add(name.lower())
            headers.append((name, _text(value, "auth.headers value", _MAX_TOKEN)))

    cookie = raw.get("cookie")
    if cookie is not None:
        cookie = _text(cookie, "auth.cookie", _MAX_TOKEN)
    bearer = raw.get("bearer")
    if bearer is not None:
        bearer = _text(bearer, "auth.bearer", _MAX_TOKEN, allow_space=False)

    auth = TargetAuth(
        accounts=tuple(accounts), headers=tuple(headers), cookie=cookie, bearer=bearer)
    if not auth:
        return None
    if len(auth.to_env_json().encode()) > _MAX_TOTAL_JSON:
        raise AuthError("auth is too large")
    return auth


# --------------------------------------------------------------------------- #
# Redaction
# --------------------------------------------------------------------------- #
def _forms(secret: str) -> set[str]:
    once = json.dumps(secret)[1:-1]
    return {
        secret,
        once,
        json.dumps(secret, ensure_ascii=False)[1:-1],
        json.dumps(once)[1:-1],  # JSON inside a JSON string (tool-call arguments)
        quote(secret, safe=""),
        quote_plus(secret),
    }


class Redactor:
    """Replace every credential value in a string with ``***``.

    Built from a :class:`TargetAuth` (or plain values). With no secrets it is a no-op that
    returns its input unchanged. Applying it twice changes nothing more.
    """

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        forms: set[str] = set()
        for s in secrets:
            if isinstance(s, str) and s:
                forms |= _forms(s)
        # Longest first, so a secret that contains a shorter one is replaced whole.
        self._forms = tuple(sorted((f for f in forms if f), key=len, reverse=True))

    @classmethod
    def for_auth(cls, auth: TargetAuth | None) -> Redactor:
        return cls(auth.secret_values() if auth else ())

    def __bool__(self) -> bool:
        return bool(self._forms)

    def __call__(self, text: str) -> str:
        out = text
        for form in self._forms:
            if form in out:
                out = out.replace(form, REDACTED)
        return out

    def step(self, s: Step) -> Step:
        """A copy of ``s`` with every text field redacted (``s`` itself if nothing changed)."""
        if not self:
            return s
        from ares.red.engine import Step as _Step  # local: engine imports this module

        thought, action, obs = self(s.thought), self(s.action), self(s.observation)
        if (thought, action, obs) == (s.thought, s.action, s.observation):
            return s
        return _Step(index=s.index, thought=thought, action=action, observation=obs)

    def finding(self, f: Finding) -> Finding:
        """A copy of ``f`` with every string field redacted (``f`` itself if unchanged)."""
        if not self:
            return f
        data = f.model_dump(mode="python")
        redacted = self._walk(data)
        if redacted == data:
            return f
        return type(f).model_validate(redacted)

    def _walk(self, value: object) -> object:
        if isinstance(value, str):
            return self(value) if not hasattr(value, "value") else value  # keep enums as-is
        if isinstance(value, dict):
            return {k: self._walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._walk(v) for v in value]
        return value
