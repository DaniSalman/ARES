"""Remove credential-bearing URL parts and common token forms from graph text."""

import re

_URL_RE = re.compile(r"""https?://[^\s'"<>]+""", re.IGNORECASE)
_BEARER_RE = re.compile(r"""(?i)(Bearer\s+)[^\s'"`]+""")
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def _redact_url(match: re.Match[str]) -> str:
    url = match.group().split("?", 1)[0].split("#", 1)[0]
    scheme, separator, rest = url.partition("://")
    authority, slash, path = rest.partition("/")
    return f"{scheme}{separator}{authority.rsplit('@', 1)[-1]}{slash}{path}"


def redact_graph_text(text: str) -> str:
    """Keep URL origins and paths while omitting user info, queries, and fragments."""
    text = _URL_RE.sub(_redact_url, text)
    return _JWT_RE.sub("***", _BEARER_RE.sub(r"\1***", text))
