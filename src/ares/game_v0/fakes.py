"""Scripted Red and Blue, so the loop can be tested with no model and no cost.

They are test doubles, not agents. A game played with them shows that the
controller and verifier work; it is not evidence about any real agent.
"""

from __future__ import annotations

from ares.game_v0.adapters import RedReply, RemediationReply, RemediationRequest, workspace_diff
from ares.game_v0.models import Candidate, GameFinding

# One edit = {relative path: new file content, or None to delete the file}.
Edit = dict[str, str | None]


class FakeRed:
    """Returns a scripted list per ``explore`` call, and scripted variants on ``bypass``."""

    def __init__(
        self,
        explores: list[list[Candidate]] | None = None,
        variants: dict[str, list[Candidate]] | None = None,
    ) -> None:
        self._explores = list(explores or [])
        self._variants = dict(variants or {})
        self.explore_calls = 0
        self.bypass_calls = 0

    def explore(self, target_url: str) -> RedReply:
        index = self.explore_calls
        self.explore_calls += 1
        found = self._explores[index] if index < len(self._explores) else []
        return RedReply(candidates=list(found))

    def bypass(self, target_url: str, fixed: list[GameFinding]) -> RedReply:
        self.bypass_calls += 1
        found: list[Candidate] = []
        for finding in fixed:
            found.extend(self._variants.pop(finding.id, []))
        return RedReply(candidates=found)


class FakeBlue:
    """Per finding, a list of edits: one per attempt (the last one repeats).

    Modes are just different edits: a good fix, an empty edit (no fix), an edit
    that breaks the app, an edit that touches a protected file, a fix that
    covers the original exploit but not its variant.
    """

    def __init__(self, edits: dict[str, list[Edit]]) -> None:
        self._edits = edits
        self.requests: list[RemediationRequest] = []

    def remediate(self, request: RemediationRequest) -> RemediationReply:
        self.requests.append(request)
        plan = self._edits.get(request.finding_id, [{}])
        edit = plan[min(request.attempt - 1, len(plan) - 1)]
        for relative, content in edit.items():
            path = request.workspace / relative
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
        return RemediationReply(diff=workspace_diff(request.workspace), claimed_verdict="fixed")
