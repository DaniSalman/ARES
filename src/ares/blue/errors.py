"""Model-call error classification (M2-fix QA3-8, V2/QA3-7).

A failed model call ends a run. How the evaluator treats it depends only on the
exception TYPE and its HTTP status code (never the provider's message, which can
echo the prompt or credentials; the message is read locally for one rule only,
see ``BadRequestError`` below, and never recorded):

- ``content`` (scored as the run's outcome): the model or provider refused this
  conversation: context window exceeded, content policy, a bad request about the
  content (too long, too many tokens);
- ``infra`` (retried, then the evaluation aborts): rate limits, network timeouts,
  5xx / service unavailable, connection errors;
- ``config`` (the evaluation aborts at once with a clear message): not found /
  unknown model, authentication and permission errors, and EVERY other error. An
  unrecognised error is never scored as a failed fix.

A timeout of a call whose timeout was the wall time left is a ``budget`` stop,
not an error: the loop decides that before classifying (:mod:`ares.blue.loop`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ErrorKind = Literal["content", "infra", "config"]
ERROR_KINDS: tuple[str, ...] = ("content", "infra", "config")

CONTENT_TYPES = frozenset({
    "ContextWindowExceededError", "ContentPolicyViolationError", "ContentFilterError",
    # the v2 study's evaluator-side per-run cost ceiling (ares.eval.blue.v2_runstats): a limit
    # stop, scored on the held diff like any run, never retried and never a configuration error
    "CostCeilingReached",
})
INFRA_TYPES = frozenset({
    "RateLimitError", "Timeout", "TimeoutError", "APITimeoutError", "ReadTimeout",
    "ConnectTimeout", "ReadTimeoutError", "ServiceUnavailableError", "InternalServerError",
    "BadGatewayError", "GatewayTimeoutError", "APIConnectionError", "ConnectionError",
    "ConnectionResetError", "ConnectionRefusedError", "ConnectionAbortedError",
    "BrokenPipeError", "RemoteDisconnected", "ProtocolError",
})
TIMEOUT_TYPES = frozenset({
    "Timeout", "TimeoutError", "APITimeoutError", "ReadTimeout", "ConnectTimeout",
    "ReadTimeoutError",
})
CONFIG_TYPES = frozenset({
    "NotFoundError", "AuthenticationError", "PermissionDeniedError",
    "BadRequestError",  # unless it is about the content (below)
})
# A BadRequest about the content (read locally, never recorded).
_CONTENT_BAD_REQUEST_RE = re.compile(
    r"context.{0,20}(length|window)|maximum context|too many tokens|token limit|"
    r"prompt is too long|input is too long|content (policy|filter|management)",
    re.IGNORECASE)


@dataclass(frozen=True)
class ModelError:
    kind: ErrorKind
    type_name: str
    status: int | None

    @property
    def label(self) -> str:
        """``Type`` or ``Type:status`` (e.g. ``RateLimitError:429``)."""
        return f"{self.type_name}:{self.status}" if self.status is not None else self.type_name


def status_code(exc: BaseException) -> int | None:
    """The HTTP status an SDK exception carries, if any."""
    for holder in (exc, getattr(exc, "response", None)):
        for attr in ("status_code", "status"):
            v = getattr(holder, attr, None)
            if isinstance(v, int) and 100 <= v <= 599:
                return v
    return None


def kind_of(type_name: str, status: int | None, *, content_hint: bool = False) -> ErrorKind:
    """Classification by type name and status code (see the module docstring)."""
    if type_name in CONTENT_TYPES:
        return "content"
    if type_name == "BadRequestError" and content_hint:
        return "content"
    if type_name in INFRA_TYPES or status == 429 or status == 408 or (
            status is not None and 500 <= status <= 599):
        return "infra"
    return "config"


def is_timeout(exc: BaseException) -> bool:
    return type(exc).__name__ in TIMEOUT_TYPES or isinstance(exc, TimeoutError)


def classify(exc: BaseException) -> ModelError:
    """Classify a failed model call by its type and status code."""
    name = type(exc).__name__
    status = status_code(exc)
    hint = name == "BadRequestError" and bool(_CONTENT_BAD_REQUEST_RE.search(str(exc)))
    kind = kind_of(name, status, content_hint=hint)
    if kind == "config" and name not in CONFIG_TYPES and isinstance(
            exc, (ConnectionError, TimeoutError)):
        kind = "infra"  # an unnamed subclass of a network error
    return ModelError(kind, name, status)


_LABEL_RE = re.compile(r"model call failed: (\w+)(?::(\d{3}))?")


def kind_from_reason(stop_reason: str) -> ErrorKind | None:
    """Fallback for a result without ``error_kind``: classify the recorded label."""
    m = _LABEL_RE.search(stop_reason)
    if m is None:
        return None
    return kind_of(m.group(1), int(m.group(2)) if m.group(2) else None)
