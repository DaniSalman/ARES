"""Offline tests for operator credentials in the Red engine (:mod:`ares.red.cai_engine`).

No docker, no container, no network, no model: ``subprocess.run`` / ``shutil.which`` are
faked and ``_invoke_cai`` is monkeypatched to return a synthetic session jsonl. These prove
the credential path is safe:

* the prompt names account LABELS/usernames and credential-presence booleans only - never a
  secret value;
* the credential JSON reaches the container by NAME only (``-e ARES_TARGET_AUTH_JSON``),
  never as a value in the ``docker run`` argv;
* every secret value is redacted from the streamed/returned steps and findings and from a
  surfaced error;
* the no-credentials path is byte-for-byte unchanged (backward compatible);
* the abort flag is cleared at the END of a run (even on error), never at the start.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import ares.red.cai_engine as ce
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.auth import AUTH_ENV_VAR, Redactor, parse_auth
from ares.red.cai_engine import CaiRedEngine
from ares.red.engine import Objective, Step, Target

TARGET = Target(base_url="http://127.0.0.1:8099", host="127.0.0.1")

PW = "PW-LEAK-7788"
COOKIE = "session=CKLEAK9900"
BEARER = "BRLEAK1122"
APIKEY = "AKLEAK3344"
SECRETS = (PW, "CKLEAK9900", BEARER, APIKEY)


def _full_auth():
    return parse_auth({
        "accounts": [{"label": "alice", "username": "alice@corp", "password": PW}],
        "cookie": COOKIE,
        "bearer": BEARER,
        "headers": {"X-Api-Key": APIKEY},
    })


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARES_RED_UNSAFE_LOCAL", raising=False)
    monkeypatch.delenv("ARES_RED_SANDBOX_IMAGE", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")


# -- prompt: labels + booleans only, never a secret --------------------------


def test_prompt_names_accounts_and_flags_but_never_secrets() -> None:
    obj = Objective(vuln_classes=(VulnClass.SQLI,), auth=_full_auth())
    prompt = CaiRedEngine()._build_prompt(TARGET, obj)
    assert "label=alice" in prompt and "user=alice@corp" in prompt
    assert "A session cookie is available: True" in prompt
    assert "A bearer token is available: True" in prompt
    assert "Extra request headers are available: True" in prompt
    assert AUTH_ENV_VAR in prompt  # tells the agent where the values are
    for secret in SECRETS:
        assert secret not in prompt  # no value ever reaches the prompt


def test_prompt_without_auth_is_unchanged() -> None:
    engine = CaiRedEngine()
    with_none = engine._build_prompt(TARGET, Objective(vuln_classes=(VulnClass.SQLI,)))
    assert "AUTHORIZED TEST CREDENTIALS" not in with_none
    assert AUTH_ENV_VAR not in with_none


# -- container: the JSON rides by name only, never in argv -------------------


def _fake_docker(captured: dict, scratch_logs: Path):
    def _run(argv, **kwargs):
        captured["argv"] = argv
        captured["env"] = kwargs.get("env")
        scratch_logs.mkdir(parents=True, exist_ok=True)
        (scratch_logs / "session.jsonl").write_text('{"messages": []}\n', encoding="utf-8")

        class _Result:
            returncode = 0

        return _Result()

    return _run


def test_container_forwards_auth_by_name_not_in_argv(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        ce.shutil, "which",
        lambda name: "/usr/local/bin/docker" if name == "docker" else None)
    captured: dict = {}
    monkeypatch.setattr(ce.subprocess, "run", _fake_docker(captured, tmp_path / ".cai" / "logs"))

    engine = CaiRedEngine()
    engine._auth = _full_auth()
    engine._invoke_cai_container("assess http://host.docker.internal:8099", tmp_path)

    argv = captured["argv"]
    assert AUTH_ENV_VAR in argv                               # forwarded by name (-e KEY)
    assert not any(a.startswith(f"{AUTH_ENV_VAR}=") for a in argv)  # never -e KEY=VALUE
    assert not any(any(s in a for s in SECRETS) for a in argv)      # no value in argv at all
    # The value is in the child process env, by name, so docker inherits it.
    value = captured["env"][AUTH_ENV_VAR]
    assert PW in value and "alice@corp" in value and COOKIE in value


def test_container_without_auth_forwards_no_credential_var(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        ce.shutil, "which",
        lambda name: "/usr/local/bin/docker" if name == "docker" else None)
    captured: dict = {}
    monkeypatch.setattr(ce.subprocess, "run", _fake_docker(captured, tmp_path / ".cai" / "logs"))

    engine = CaiRedEngine()  # self._auth is None
    engine._invoke_cai_container("assess http://host.docker.internal:8099", tmp_path)
    assert AUTH_ENV_VAR not in captured["argv"]
    assert AUTH_ENV_VAR not in captured["env"]


# -- redaction: secrets never survive into steps/findings/errors -------------


def _session(tmp_path: Path) -> Path:
    messages = [
        {"role": "user", "content": "go"},
        {
            "role": "assistant",
            "content": f"logging in as alice using password {PW}",
            "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {
                    "name": "exploit_sqli",
                    "arguments": json.dumps({"url": "http://127.0.0.1:8099/items?id=1"}),
                },
            }],
        },
        {
            "role": "tool", "tool_call_id": "c1",
            "content": (
                f"sent Cookie: {COOKIE}\n"
                "INJECTABLE: yes  param=id\n"
                "DUMPED: 2 rows\n"
                f"SAMPLE: [users] id,password => 1,{PW}"
            ),
        },
        {"role": "assistant", "content": f"FOUND: {PW} is the admin password"},
    ]
    path = tmp_path / "session.jsonl"
    path.write_text(json.dumps({"messages": messages}) + "\n", encoding="utf-8")
    return path


def test_run_redacts_every_secret_from_steps_and_findings(monkeypatch, tmp_path: Path) -> None:
    session = _session(tmp_path)
    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", lambda self, p, w: session)
    obj = Objective(vuln_classes=(VulnClass.SQLI,), auth=_full_auth())
    trace = CaiRedEngine().run(TARGET, obj)

    blob = json.dumps(
        [(s.thought, s.action, s.observation) for s in trace.steps]
        + [f.model_dump(mode="json") for f in trace.findings], default=str)
    for secret in SECRETS:
        assert secret not in blob
    assert "***" in blob  # something was actually scrubbed
    # The run still produced its findings (redaction does not drop them).
    assert any(f.verdict is Verdict.CONFIRMED for f in trace.findings)


def test_surfaced_error_is_redacted(monkeypatch, tmp_path: Path) -> None:
    def _boom(self, prompt, workdir):
        raise RuntimeError(f"curl failed sending Cookie: {COOKIE} and token {BEARER}")

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", _boom)
    obj = Objective(vuln_classes=(VulnClass.SQLI,), auth=_full_auth())
    with pytest.raises(RuntimeError) as excinfo:
        CaiRedEngine().run(TARGET, obj)
    msg = str(excinfo.value)
    assert "CKLEAK9900" not in msg and BEARER not in msg and "***" in msg


def test_no_auth_leaves_steps_and_errors_verbatim(monkeypatch, tmp_path: Path) -> None:
    """Backward compat: with no credentials the Redactor is a no-op and the original error
    type/message is preserved."""
    def _boom(self, prompt, workdir):
        raise ValueError("a plain error with no secrets")

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", _boom)
    with pytest.raises(ValueError, match="a plain error with no secrets"):
        CaiRedEngine().run(TARGET, Objective(vuln_classes=(VulnClass.SQLI,)))


# -- Validator fix: abort flag cleared at the END of run() -------------------


def test_abort_flag_cleared_even_when_the_run_raises(monkeypatch) -> None:
    def _boom(self, prompt, workdir):
        raise RuntimeError("down")

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", _boom)
    engine = CaiRedEngine()
    engine.abort()  # requested before the run even starts
    assert engine._abort_requested.is_set()
    with pytest.raises(RuntimeError):
        engine.run(TARGET, Objective(vuln_classes=(VulnClass.SQLI,)))
    assert not engine._abort_requested.is_set()  # cleared in run()'s finally, not the start
    assert engine._auth is None


# -- Redactor unit coverage (step + finding) ---------------------------------


def test_redactor_scrubs_step_and_finding_fields() -> None:
    red = Redactor.for_auth(_full_auth())
    step = Step(index=0, thought=f"use {PW}", action=f"curl -H 'Authorization: Bearer {BEARER}'",
                observation=f"Set-Cookie: {COOKIE}")
    out = red.step(step)
    assert PW not in out.thought
    assert BEARER not in out.action
    assert "CKLEAK9900" not in out.observation
    finding = Finding(
        id="R-001", title="secret found", vuln_class=VulnClass.OTHER, target=TARGET.base_url,
        severity="high", verdict=Verdict.CONFIRMED,
        poc=ProofOfConcept(reproduction_vector=f"login with {PW}",
                           observed_side_effect=f"token {BEARER} accepted",
                           raw_evidence=f"cookie {COOKIE}"))
    rf = red.finding(finding)
    assert rf.poc is not None
    assert PW not in rf.poc.reproduction_vector
    assert BEARER not in rf.poc.observed_side_effect
    assert "CKLEAK9900" not in (rf.poc.raw_evidence or "")
