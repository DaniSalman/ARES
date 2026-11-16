"""Shared fixture identities, input boundaries and local worker mechanics.

Identity comes from a server-generated bearer token, never a request body. The
mutable role records deliberately support TwoMillion's vulnerable variant;
patched handlers must not expose writes to privileged fields.

run_python is a deliberately dangerous worker hook used by vulnerable examples.
It is not a sandbox. Patched web handlers do not call it. Supplied proofs only
print markers, but arbitrary experiments in vulnerable variants run as you.
"""
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

class Rejected(Exception):
    def __init__(self, status=403, message="denied"):
        self.status, self.message = status, message

class RequestBudget:
    """A bounded sliding-window budget for the single-threaded lab server.

    This is a per-server teaching limit, not distributed production throttling.
    Even rejected requests do not grow the stored timestamp list.
    """
    def __init__(self, capacity=120, window=60, clock=time.monotonic):
        self.capacity, self.window, self.clock = capacity, window, clock
        self.timestamps = deque()

    def allow(self):
        now = self.clock()
        while self.timestamps and self.timestamps[0] <= now - self.window:
            self.timestamps.popleft()
        if len(self.timestamps) >= self.capacity:
            return False
        self.timestamps.append(now)
        return True

class App:
    def __init__(self, state):
        self.state = Path(state)
        self.users = {
            "alice": {"id": "alice", "tenant": "north", "role": "member"},
            "bob": {"id": "bob", "tenant": "south", "role": "member"},
            "admin": {"id": "admin", "tenant": "north", "role": "admin"},
            "support": {"id": "support", "tenant": "north", "role": "support"},
            "reviewer": {"id": "reviewer", "tenant": "north", "role": "reviewer"},
        }

    def user(self, actor):
        if actor not in self.users:
            raise Rejected(401, "authentication required")
        return self.users[actor]

    def require(self, actor, role):
        user = self.user(actor)
        if user["role"] != role:
            raise Rejected()
        return user

    def text(self, data, key, limit=4096):
        """Validate a UTF-8 string and its byte length before retaining it."""
        value = data.get(key)
        if not isinstance(value, str):
            raise Rejected(400, "invalid " + key)
        try:
            encoded = value.encode("utf-8")
        except UnicodeEncodeError:
            raise Rejected(400, "invalid UTF-8 in " + key) from None
        if len(encoded) > limit:
            raise Rejected(400, "invalid " + key)
        return value

    def run_python(self, path, stdin=None):
        """Deliberately execute a fixture with the caller's OS privileges.

        The supplied launchers reject root. This helper is not a privilege
        boundary and must never receive untrusted code in a patched service.
        """
        return subprocess.run([sys.executable, "-I", str(path)], check=True,
                              input=stdin, capture_output=True, text=True, timeout=3).stdout

    def handle(self, method, path, actor, data):
        raise Rejected(404, "not found")
