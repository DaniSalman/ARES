"""Structural scope enforcement for ARES.

Nothing in ARES touches a target except through the guard in this package. The
guard is default-deny: a host is allowed only if it matches the compiled
allowlist (exact hostname match, or an IP literal inside an allowed CIDR). It is
checked *before* any command runs or socket opens, independently of model
reasoning. See docs/RULES_OF_ENGAGEMENT.md.
"""

from ares.scope.allowlist import Allowlist, load_allowlist
from ares.scope.guard import ScopeError, ScopeGuard

__all__ = ["Allowlist", "load_allowlist", "ScopeError", "ScopeGuard"]
