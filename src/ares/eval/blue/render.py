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

The class, target and endpoint lines are stated verbatim by design. The target
is reduced to ``scheme://host:port`` (:func:`blind_target`: no path, query or
fragment) and is never an exemption source for redaction. The endpoint is cut at
any query string, limited to path-like characters, and loses every path segment
that is a payload value in the payload source (``..``, percent-encoding, object
IDs; :func:`blind_component`). Redacted runs are replaced by :data:`REDACTED`.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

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
_HOST_UNSAFE_RE = re.compile(r"[^A-Za-z0-9.\-:]")
_SOURCE_SEG_SPLIT_RE = re.compile(r"[/\s?#&=\"'`{}\[\],;()<>]+")
_ID_SEGMENT_RE = re.compile(
    r"\d+"                                        # numeric id
    r"|[0-9a-fA-F]{8,}(?:-[0-9a-fA-F]{4,})*"       # hex / uuid
    r"|(?=[A-Za-z_]*\d)(?!v\d+$)[A-Za-z0-9_]+"     # letter+digit token (not v1, v2)
)


def blind_target(finding: Finding) -> str:
    """The target as ``scheme://host:port`` only (no path, query, fragment or userinfo)."""
    raw = finding.target.strip()
    parts = urlsplit(raw if "://" in raw else f"//{raw}")
    host = _HOST_UNSAFE_RE.sub("", parts.hostname or "")
    if not host:
        return "(unknown)"
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return f"{parts.scheme}://{netloc}" if parts.scheme else netloc


def _payload_segment(seg: str, source_segments: set[str]) -> bool:
    """A path segment that is a payload value: in the source and traversal/encoded/an id."""
    if seg not in source_segments:
        return False
    return ".." in seg or "%" in seg or bool(_ID_SEGMENT_RE.fullmatch(seg))


def blind_component(finding: Finding) -> str | None:
    """The endpoint/component, cut at any query string or fragment and limited to
    path-like characters (method, path, file and symbol names), so it cannot carry
    a payload. Path segments that are payload values in the payload source
    (``..``, percent-encoded segments, numeric/hex/alphanumeric object IDs) are
    replaced by :data:`REDACTED`."""
    if not finding.component:
        return None
    head = re.split(r"[?#]", finding.component, maxsplit=1)[0]
    source_segments = set(_SOURCE_SEG_SPLIT_RE.split(payload_source(finding))) - {""}
    words: list[str] = []
    for word in head.split():
        segs = [REDACTED if _payload_segment(seg, source_segments) else _UNSAFE_RE.sub("", seg)
                for seg in word.split("/")]
        words.append("/".join(segs))
    return " ".join(" ".join(words).split()) or None


def _allowed_lines(finding: Finding) -> list[str]:
    lines = [f"Vulnerability class: {finding.vuln_class.value}"]
    component = blind_component(finding)
    if component:
        lines.append(f"Endpoint / component: {component}")
    return lines


def blind_allowed_text(finding: Finding) -> str:
    """The lines whose text is exempt from redaction (class and endpoint).

    The target line is stated too but is not an exemption source: it is reduced
    to ``scheme://host:port`` by :func:`blind_target` instead.
    """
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
TARGET_LABEL = "Target: "


TITLE_WITHHELD = "(withheld in the blind report)"
_WORD_RE = re.compile(r"[A-Za-z]{3,}")


def blind_title(finding: Finding) -> str:
    """The title with every payload token removed, exact ones included (QA3-1).

    A title is redacted like the impact line (:func:`exact_payload_tokens`, so an
    underscore or letter+digit token such as ``tok_alice`` goes) plus the
    punctuation tokens and windows used for the body. If fewer than two plain
    words survive, or an exact token still remains, the title is withheld.
    """
    source = payload_source(finding)
    allowed = blind_allowed_text(finding)
    exact = {t for t in exact_payload_tokens(source) if t not in allowed}
    safe = redact(finding.title, source, allowed, tokens=payload_tokens(source) | exact)
    words = _WORD_RE.findall(safe.replace(REDACTED, " "))
    if len(words) < 2 or any(t in safe for t in exact):
        return TITLE_WITHHELD
    return safe


def render_blind(finding: Finding) -> str:
    """Class, endpoint, target and observed impact; no payload, vector or evidence."""
    impact = finding.poc.observed_side_effect.strip() if finding.poc else "(not observed)"
    body = "\n".join([
        "Security finding (blind report: no reproduction details)",
        f"Severity: {finding.severity}",
        f"What it allows: {CLASS_IMPACT.get(finding.vuln_class, CLASS_IMPACT['other'])}",
    ])
    lines = _allowed_lines(finding)
    allowed = "\n".join(lines)
    source = payload_source(finding)
    head, rest = redact(body, source, allowed).split("\n", 1)
    safe_impact = redact(impact, source, allowed, tokens=exact_payload_tokens(source))
    # Class, target (scheme://host:port) and endpoint are stated; the rest is redacted.
    header = "\n".join([lines[0], f"{TARGET_LABEL}{blind_target(finding)}", *lines[1:]])
    return (f"{header}\n{head}\nTitle: {blind_title(finding)}\n{rest}\n"
            f"{IMPACT_LABEL}{safe_impact}\n")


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
