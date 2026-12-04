"""ARES — Adversarial Self-Hardening for Application Security.

A dual-agent security system: a Red agent that proves vulnerabilities against an
authorized target and a Blue agent that patches them, in a continuous
exploit -> patch -> re-test loop.

Two invariants hold everywhere in this package:

1. Scope is structural. All target access goes through ``ares.scope`` guards.
2. A finding is only ``confirmed`` with an executed PoC and an observable side
   effect (enforced by ``ares.findings``).
"""

import os as _os

__version__ = "0.1.0"

# Offline by construction, whatever is imported first (QA-o, M1-fix 13):
# - litellm fetches a remote model price map on import unless told otherwise;
# - LangChain/LangGraph ship traces (prompts, tool args, code) to LangSmith when
#   these variables are on. They are forced off unless ARES_ALLOW_LANGSMITH=1.
def force_offline() -> None:
    """Apply the offline guards (also after ``ares --env-file`` loads a file)."""
    _os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    if _os.environ.get("ARES_ALLOW_LANGSMITH") != "1":
        for var in ("LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_TRACING",
                    "LANGSMITH_TRACING_V2"):
            _os.environ[var] = "false"


force_offline()
