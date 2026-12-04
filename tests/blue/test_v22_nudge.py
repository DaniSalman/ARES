"""Blue v2.2, root cause 4 (2026-12-04): the no-progress nudge asks for the root cause and why the
other fixes considered would not close it, instead of "make the edit", and comes later.

The round-3 note ended "make the edit, or call your phase's exit tool" and pushed runs into a
premature commit. ``NOTE_ROOT_CAUSE`` (v2.2 configs, ``nudge_style: root_cause``, first nudge at 40
calls) asks for the root cause and the rejected alternatives and does not say to edit. The default
nudge (``NOTE``, 30 calls) is the round-3 one. No model."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from bluefakes import calls
from v2kit import SUBMIT as SUBMIT_V2
from v2kit import make_deps, siblings_task

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v22 import V22Arm
from ares.blue.config import V2Config, V22Config, load_config
from ares.blue.loop import FakeLLM
from ares.blue.tools.progress_nudge import (
    NOTE,
    NOTE_ROOT_CAUSE,
    NudgeState,
    progress_nudge_tools,
)
from ares.eval.blue.cases import REPO_ROOT

LIMIT_TALK = re.compile(r"budget|limit|remaining|calls left|reserve|probe|attack|exploit", re.I)
READ = ("read", {"path": "routes.py", "end": 5})


def test_the_text_asks_for_the_root_cause_and_the_rejected_fixes_not_for_an_edit() -> None:
    text = NOTE_ROOT_CAUSE
    assert text.startswith("[ARES note] ")
    assert "root cause" in text and "why the other fixes you considered would not close it" in text
    assert "make the edit" not in text.lower() and "exit tool" not in text
    assert "edit" not in text.lower()  # no push to commit a change
    assert LIMIT_TALK.search(text) is None
    assert not any(ch.isdigit() for ch in text)  # no count is shown
    assert text != NOTE


def test_the_default_note_is_the_round_3_note() -> None:
    assert "make the edit" in NOTE and "exit tool" in NOTE
    assert "what you now think the vulnerable code is and what its fix is" in NOTE


def test_the_wrapper_appends_the_note_it_is_given_and_defaults_to_the_round_3_one(
        tmp_path: Path) -> None:
    from v2fakes import make_rig

    from ares.blue.tools import toolkit
    from ares.eval.blue.protocol import Usage

    rig = make_rig(tmp_path, {"app.py": "x = 1\n"})
    for note, expect in ((NOTE_ROOT_CAUSE, NOTE_ROOT_CAUSE), (None, NOTE)):
        kw = {} if note is None else {"note": note}
        tools = progress_nudge_tools(toolkit(rig.ctx), rig.diag, after=2, state=NudgeState(), **kw)
        outs = []
        for _ in range(2):
            rig.ctx.meter.charge(Usage(tool_calls=1))
            outs.append(tools["read"].invoke(tools["read"].parse({"path": "app.py"})).text)
        assert outs[1].endswith(expect) and expect not in outs[0]
        other = NOTE if expect is NOTE_ROOT_CAUSE else NOTE_ROOT_CAUSE
        assert other not in outs[1]


def _cfg(arm: str, cls, **over):  # type: ignore[no-untyped-def]
    return cls.model_validate({"arm": arm, "graph_first": False, "repo_map": False, **over})


def _last_tool_result(llm: FakeLLM) -> str:
    return [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"][-1]


def test_the_v22_arm_appends_the_root_cause_note_and_v2_still_appends_the_round_3_note(
        tmp_path: Path) -> None:
    for sub, arm_cls, cfg, want, other in (
            ("v22", V22Arm, _cfg("ares-blue-v22", V22Config, no_progress_nudge=2),
             NOTE_ROOT_CAUSE, NOTE),
            ("v2", V2Arm, _cfg("ares-blue-v2", V2Config, no_progress_nudge=2),
             NOTE, NOTE_ROOT_CAUSE)):
        task, _ = siblings_task(tmp_path / sub)
        llm = FakeLLM([calls(READ), calls(READ), calls(SUBMIT_V2)])
        res = arm_cls(make_deps(llm, tmp_path / sub), cfg).remediate(task)
        assert res.stopped_by == "submit"
        got = _last_tool_result(llm)
        assert got.endswith(want) and other not in got


def test_the_act_style_gives_the_v22_arm_the_round_3_note(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(READ), calls(READ), calls(SUBMIT_V2)])
    cfg = _cfg("ares-blue-v22", V22Config, no_progress_nudge=2, nudge_style="act")
    V22Arm(make_deps(llm, tmp_path), cfg).remediate(task)
    assert _last_tool_result(llm).endswith(NOTE)


def test_the_shipped_v22_configs_nudge_later_than_round_3_and_ask_for_the_root_cause() -> None:
    for arm in ("ares-blue-v22", "ares-blue-v22-sweep"):
        cfg = load_config(REPO_ROOT / "configs" / "blue" / "v22" / f"{arm}.yaml")
        assert isinstance(cfg, V22Config)
        assert cfg.nudge_style == "root_cause" and cfg.no_progress_nudge == 40
        assert cfg.graph_first_lexical is True
    assert V22Config.model_validate({"arm": "ares-blue-v22"}).no_progress_nudge == 40
    assert V2Config.model_validate({"arm": "ares-blue-v2"}).no_progress_nudge == 30
    with pytest.raises(ValueError):
        V22Config.model_validate({"arm": "ares-blue-v22", "nudge_style": "edit"})
