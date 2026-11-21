"""Blind and full report rendering from a Red ``Finding`` (task 5.3).

Spec "Exploit-exposure ablation": ``blind`` gives the vulnerability class, the
endpoint and the observed impact, with no payload or reproduction vector;
``full`` gives the complete finding, including its ``ProofOfConcept``.

The payload source is the PoC's ``reproduction_vector`` plus every line of
``raw_evidence`` except the observed-impact line itself (the line that states
``observed_side_effect``, which the blind report is meant to keep). From it:

- no :data:`WINDOW`-character substring appears anywhere in the blind text;
- outside the "Observed impact" line, no payload-like token appears
  (:data:`MIN_TOKEN`+ characters containing punctuation, such as ``' OR 1=1--``
  fragments or a query string);
- inside the "Observed impact" line only exact payload substrings are removed
  (:func:`exact_payload_tokens`), so the impact sentence stays readable.

Limit: a payload shorter than :data:`WINDOW` characters made only of plain
letters (no punctuation, underscore or digit) can survive in the impact line.

The class, target and endpoint lines are stated verbatim by design (the
endpoint cut at any query string and limited to path-like characters). Redacted
runs are replaced by :data:`REDACTED`.
"""

from __future__ import annotations

import re

from ares.findings import Finding, VulnClass

WINDOW = 12  # long enough not to eat narrative phrases; short payloads are tokens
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


def _is_impact_line(line: str, impact: str) -> bool:
    """True for the evidence line that states the observed side effect."""
    text = line.strip().removeprefix(">>>").strip()
    if not text or not impact:
        return False
    return impact in text


def payload_source(finding: Finding) -> str:
    """The text a blind report must not reveal (empty without a PoC).

    The reproduction vector plus every ``raw_evidence`` line other than the
    observed-impact line.
    """
    if finding.poc is None:
        return ""
    impact = finding.poc.observed_side_effect.strip()
    evidence = [ln for ln in (finding.poc.raw_evidence or "").splitlines()
                if not _is_impact_line(ln, impact)]
    return "\n".join([finding.poc.reproduction_vector, *evidence])


_PIECE_SPLIT_RE = re.compile(r'[\\"{}\[\],;]+')


def _pieces(source: str) -> set[str]:
    """Whitespace tokens of ``source`` plus their pieces between JSON/quoting delimiters."""
    out: set[str] = set()
    for tok in _SPLIT_RE.split(source):
        out.add(tok)
        out.update(_PIECE_SPLIT_RE.split(tok))
    return out


def payload_tokens(source: str) -> set[str]:
    """Tokens (and delimiter-separated pieces) with punctuation, :data:`MIN_TOKEN`+ long."""
    return {t for t in _pieces(source) if len(t) >= MIN_TOKEN and _PUNCT_RE.search(t)}


_SENTENCE_PUNCT = ".,;:!?()[]<>\"'`"


_MIXED_RE = re.compile(r"(?=.*[A-Za-z])(?=.*\d)")
_POSSESSIVE_RE = re.compile(r"[A-Za-z]+'s")


def exact_payload_tokens(source: str) -> set[str]:
    """Exact payload substrings, removed even from the observed-impact line.

    Whitespace tokens of ``source`` that, once surrounding sentence punctuation
    is stripped, still carry internal punctuation (``id=2``, ``'1'='1``, a URL,
    an e-mail), an underscore (``tok_alice``), or both letters and digits
    (``admin123``, ``0xDEADBEEF``). English possessives (``Bob's``) are not
    payloads.
    """
    out: set[str] = set()
    for tok in _pieces(source):
        core = tok.strip(_SENTENCE_PUNCT)
        if len(core) < MIN_TOKEN or _POSSESSIVE_RE.fullmatch(core):
            continue
        if _PUNCT_RE.search(core) or "_" in core or _MIXED_RE.match(core):
            out.add(core)
    return out


def _grams(text: str, w: int | None = None) -> set[str]:
    w = WINDOW if w is None else w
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


def redact(text: str, source: str, allowed: str = "", *, tokens: set[str] | None = None) -> str:
    """Replace every window of ``source`` and every token in ``tokens`` found in ``text``.

    ``tokens`` defaults to :func:`payload_tokens` of ``source``. Windows and
    tokens that occur in ``allowed`` are kept.
    """
    grams = _grams(source) - _grams(allowed)
    toks = payload_tokens(source) if tokens is None else tokens
    ordered = sorted((t for t in toks if t not in allowed), key=len, reverse=True)
    for _ in range(5):  # until no payload remains (a replacement cannot create one)
        marks = [False] * len(text)
        for i in range(len(text) - WINDOW + 1):
            if text[i : i + WINDOW] in grams:
                for j in range(i, i + WINDOW):
                    marks[j] = True
        for tok in ordered:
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


IMPACT_LABEL = "Observed impact: "


def render_blind(finding: Finding) -> str:
    """Class, endpoint, target and observed impact; no payload, vector or evidence."""
    impact = finding.poc.observed_side_effect.strip() if finding.poc else "(not observed)"
    body = "\n".join([
        "Security finding (blind report: no reproduction details)",
        f"Title: {finding.title}",
        f"Severity: {finding.severity}",
        f"What it allows: {CLASS_IMPACT.get(finding.vuln_class, CLASS_IMPACT['other'])}",
    ])
    allowed = blind_allowed_text(finding)
    source = payload_source(finding)
    safe_body = redact(body, source, allowed)
    safe_impact = redact(impact, source, allowed, tokens=exact_payload_tokens(source))
    # The allowed lines are kept verbatim; everything else is redacted.
    return f"{allowed}\n{safe_body}\n{IMPACT_LABEL}{safe_impact}\n"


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
