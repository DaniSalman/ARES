"""Small, deliberately local teaching harness; not a production HTTP framework."""
import json
import secrets
import subprocess
import sys
from pathlib import Path

class Rejected(Exception):
    def __init__(self, status=403, message="denied"):
        self.status, self.message = status, message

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
        value = data.get(key)
        if not isinstance(value, str) or len(value.encode()) > limit:
            raise Rejected(400, "invalid " + key)
        return value

    def run_python(self, path):
        # Fixture worker runs with the current user's privileges, never as root.
        return subprocess.run([sys.executable, "-I", str(path)], check=True,
                              capture_output=True, text=True, timeout=3).stdout

    def handle(self, method, path, actor, data):
        raise Rejected(404, "not found")
