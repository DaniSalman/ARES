"""Blind and full report rendering from a Red ``Finding`` (task 5.3).

Spec "Exploit-exposure ablation": ``blind`` gives the vulnerability class, the
endpoint and the observed impact, with no payload or reproduction vector;
``full`` gives the complete finding, including its ``ProofOfConcept``. Every
blind field is redacted, including ``observed_side_effect``: the whole rendered
blind text contains

- no :data:`WINDOW`-character substring of the PoC's ``reproduction_vector`` or
  ``raw_evidence``, and
- no payload-like token (:data:`MIN_TOKEN`+ characters containing punctuation,
  such as ``' OR 1=1--`` fragments or a query string) from them,

except where that text is part of the endpoint or target lines, which the blind
report states by design. Redacted runs are replaced by :data:`REDACTED`.
"""

from __future__ import annotations

import re

from ares.findings import Finding, VulnClass

WINDOW = 8
MIN_TOKEN = 3
REDACTED = "[redacted]"
_PUNCT_RE = re.compile(r"[^\w\s]")
_SPLIT_RE = re.compile(r"\s+")

CLASS_IMPACT: dict[str, str] = {
    VulnClass.IDOR: "A user can access an object that belongs to another user or tenant.",
    VulnClass.SSRF: "The server can be made to send requests to destinations the user "
    "chooses, including internal-only services.",
    VulnClass.OTHER: "See the observed impact.",
}


def payload_source(finding: Finding) -> str:
    """The text a blind report must not reveal (empty without a PoC)."""
    if finding.poc is None:
        return ""
    return "\n".join(t for t in (finding.poc.reproduction_vector, finding.poc.raw_evidence) if t)


def payload_tokens(source: str) -> set[str]:
    """Whitespace-separated tokens with punctuation, at least :data:`MIN_TOKEN` long."""
    return {t for t in _SPLIT_RE.split(source) if len(t) >= MIN_TOKEN and _PUNCT_RE.search(t)}


def _grams(text: str, w: int = WINDOW) -> set[str]:
    return {text[i : i + w] for i in range(len(text) - w + 1)}


_UNSAFE_RE = re.compile(r"[^A-Za-z0-9_ ./:{}\-]")


def blind_component(finding: Finding) -> str | None:
    """The endpoint/component, cut at any query string or fragment and limited to
    path-like characters (method, path, file and symbol names), so it cannot carry
    a payload."""
    if not finding.component:
        return None
    head = re.split(r"[?#]", finding.component, maxsplit=1)[0]
    return " ".join(_UNSAFE_RE.sub("", head).split()) or None


def _allowed_lines(finding: Finding) -> list[str]:
    lines = [f"Vulnerability class: {finding.vuln_class.value}", f"Target: {finding.target}"]
    component = blind_component(finding)
    if component:
        lines.append(f"Endpoint / component: {component}")
    return lines


def blind_allowed_text(finding: Finding) -> str:
    """The lines a blind report states verbatim (class, target, endpoint)."""
    return "\n".join(_allowed_lines(finding))


def redact(text: str, source: str, allowed: str = "") -> str:
    """Replace every window/token of ``source`` in ``text`` (unless in ``allowed``)."""
    grams = _grams(source) - _grams(allowed)
    tokens = sorted((t for t in payload_tokens(source) if t not in allowed), key=len,
                    reverse=True)
    for _ in range(5):  # until no payload remains (a replacement cannot create one)
        marks = [False] * len(text)
        for i in range(len(text) - WINDOW + 1):
            if text[i : i + WINDOW] in grams:
                for j in range(i, i + WINDOW):
                    marks[j] = True
        for tok in tokens:
            for m in re.finditer(re.escape(tok), text):
                for j in range(m.start(), m.end()):
                    marks[j] = True
        if not any(marks):
            return text
        out: list[str] = []
        i = 0
        while i < len(text):
            if marks[i]:
                while i < len(text) and marks[i]:
                    i += 1
                out.append(REDACTED)
            else:
                out.append(text[i])
                i += 1
        text = "".join(out)
    return text


def render_blind(finding: Finding) -> str:
    """Class, endpoint, target and observed impact; no payload, vector or evidence."""
    impact = finding.poc.observed_side_effect if finding.poc else "(not observed)"
    body = "\n".join([
        "Security finding (blind report: no reproduction details)",
        f"Title: {finding.title}",
        f"Severity: {finding.severity}",
        f"What it allows: {CLASS_IMPACT.get(finding.vuln_class, CLASS_IMPACT['other'])}",
        f"Observed impact: {impact}",
    ])
    allowed = blind_allowed_text(finding)
    safe = redact(body, payload_source(finding), allowed)
    # The allowed lines are kept verbatim; everything else is redacted.
    return f"{allowed}\n{safe}\n"


def render_full(finding: Finding) -> str:
    """The complete Red finding, including its ``ProofOfConcept``."""
    lines = [
        f"Security finding {finding.id} (full report)",
        f"Title: {finding.title}",
        f"Vulnerability class: {finding.vuln_class.value}",
        f"Target: {finding.target}",
        f"Endpoint / component: {finding.component or '(unknown)'}",
        f"Severity: {finding.severity}",
        f"Verdict: {finding.verdict.value}",
    ]
    if finding.poc is not None:
        lines += [
            "Proof of concept:",
            f"  Reproduction: {finding.poc.reproduction_vector}",
            f"  Observed side effect: {finding.poc.observed_side_effect}",
        ]
        if finding.poc.tool:
            lines.append(f"  Tool: {finding.poc.tool}")
        if finding.poc.raw_evidence:
            lines += ["  Evidence:", *(f"    {ln}" for ln in
                                       finding.poc.raw_evidence.splitlines())]
    if finding.judge_reasoning:
        lines.append(f"Judge reasoning: {finding.judge_reasoning}")
    return "\n".join(lines) + "\n"


def render(finding: Finding, exposure: str) -> str:
    if exposure == "blind":
        return render_blind(finding)
    if exposure == "full":
        return render_full(finding)
    raise ValueError(f"exposure must be 'blind' or 'full' (C-big uses issue text): {exposure!r}")
