"""Model-call error classification (M2-fix QA3-8, V2/QA3-7)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeSandbox, make_ctx

from ares.blue.errors import classify, kind_from_reason, kind_of
from ares.blue.loop import MODEL_CALL_TIMEOUT_S, BlueLoop, FakeLLM, LLMReply
from ares.blue.tools import toolkit
from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import Budget, RemediationResult
from ares.eval.blue.run import config_failure, error_kind, infra_failure


def _exc(name: str, status: int | None = None, msg: str = "boom",
         base: type[Exception] = Exception) -> Exception:
    cls = type(name, (base,), {})
    e = cls(msg)
    if status is not None:
        e.status_code = status  # type: ignore[attr-defined]
    return e


@pytest.mark.parametrize(("name", "status", "msg", "kind", "label"), [
    ("ContextWindowExceededError", 400, "x", "content", "ContextWindowExceededError:400"),
    ("ContentPolicyViolationError", None, "x", "content", "ContentPolicyViolationError"),
    ("BadRequestError", 400, "This model's maximum context length is 64k", "content",
     "BadRequestError:400"),
    ("BadRequestError", 400, "tools[0].function.name is invalid", "config",
     "BadRequestError:400"),
    ("RateLimitError", 429, "x", "infra", "RateLimitError:429"),
    ("Timeout", None, "x", "infra", "Timeout"),
    ("ServiceUnavailableError", 503, "x", "infra", "ServiceUnavailableError:503"),
    ("APIError", 502, "x", "infra", "APIError:502"),        # unmapped 5xx: by status
    ("APIConnectionError", None, "x", "infra", "APIConnectionError"),
    ("NotFoundError", 404, "model not found", "config", "NotFoundError:404"),
    ("AuthenticationError", 401, "x", "config", "AuthenticationError:401"),
    ("APIError", None, "x", "config", "APIError"),          # unknown: never scored
    ("KeyError", None, "x", "config", "KeyError"),
])
def test_classification_by_type_and_status(name: str, status: int | None, msg: str,
                                           kind: str, label: str) -> None:
    err = classify(_exc(name, status, msg))
    assert (err.kind, err.label) == (kind, label)


def test_unnamed_network_error_subclasses_are_infra() -> None:
    assert classify(_exc("WeirdSocketError", base=ConnectionError)).kind == "infra"
    assert classify(_exc("SlowThing", base=TimeoutError)).kind == "infra"


def test_status_on_the_response_object_is_used() -> None:
    e = _exc("APIStatusError")
    e.response = type("R", (), {"status_code": 500})()  # type: ignore[attr-defined]
    assert classify(e).label == "APIStatusError:500" and classify(e).kind == "infra"


def test_legacy_reason_labels_are_classified() -> None:
    assert kind_from_reason("model call failed: RateLimitError") == "infra"
    assert kind_from_reason("model call failed: APIError:503 (sample 2)") == "infra"
    assert kind_from_reason("model call failed: NotFoundError:404") == "config"
    assert kind_from_reason("model call failed: ContextWindowExceededError") == "content"
    assert kind_from_reason("no tool for 3 replies") is None
    assert kind_of("BadRequestError", 400) == "config"


def test_run_level_helpers() -> None:
    def res(**kw: Any) -> RemediationResult:
        return RemediationResult(diff="", **kw)

    assert infra_failure(res(stopped_by="error", error_kind="infra"))
    assert config_failure(res(stopped_by="error", error_kind="config"))
    assert error_kind(res(stopped_by="error", stop_reason="weird")) == "config"
    assert error_kind(res(stopped_by="budget", error_kind="infra")) is None
    assert error_kind(res(stopped_by="error", stop_reason="model call failed: Timeout")) \
        == "infra"


def _fail_once(tmp: Path, budget: Budget, exc: Exception) -> tuple[Any, FakeLLM]:
    ctx = make_ctx(tmp / "run", {"app.py": "x\n"}, sandbox=FakeSandbox(), tracer=RunTracer(),
                   budget=budget)

    def failing(_m: Any, _s: Any) -> LLMReply:
        raise exc

    llm = FakeLLM([failing])
    out = BlueLoop(llm, toolkit(ctx), ctx.meter, ctx.tracer).run("sys", [], ["read"])
    return out, llm


def test_a_timeout_bounded_by_the_wall_time_left_is_a_budget_stop(tmp_path: Path) -> None:
    out, llm = _fail_once(tmp_path, Budget(max_tokens=100_000, max_tool_calls=9,
                                           max_wall_s=20), _exc("Timeout"))
    assert llm.timeouts[0] is not None and llm.timeouts[0] <= 20
    assert out.stopped_by == "budget" and out.error_kind is None
    assert "wall-clock budget exhausted during a model call (Timeout)" in out.reason


def test_a_timeout_at_the_per_call_cap_is_infra(tmp_path: Path) -> None:
    out, llm = _fail_once(tmp_path, Budget(max_tokens=100_000, max_tool_calls=9,
                                           max_wall_s=900), _exc("Timeout"))
    assert llm.timeouts == [MODEL_CALL_TIMEOUT_S]
    assert out.stopped_by == "error" and out.error_kind == "infra"
    assert out.reason == "model call failed: Timeout"


def test_an_error_records_its_type_status_and_kind(tmp_path: Path) -> None:
    out, _ = _fail_once(tmp_path, Budget(max_tokens=100_000, max_tool_calls=9,
                                         max_wall_s=900), _exc("RateLimitError", 429))
    assert (out.stopped_by, out.error_kind, out.reason) == (
        "error", "infra", "model call failed: RateLimitError:429")
