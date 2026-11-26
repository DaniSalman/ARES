import subprocess
import sys
import time
from collections import deque
from pathlib import Path

class Rejected(Exception):

    def __init__(self, status=403, message='denied'):
        self.status, self.message = (status, message)

class RequestBudget:

    def __init__(self, capacity=120, window=60, clock=time.monotonic):
        self.capacity, self.window, self.clock = (capacity, window, clock)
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
        self.users = {'alice': {'id': 'alice', 'tenant': 'north', 'role': 'member'}, 'bob': {'id': 'bob', 'tenant': 'south', 'role': 'member'}, 'admin': {'id': 'admin', 'tenant': 'north', 'role': 'admin'}, 'support': {'id': 'support', 'tenant': 'north', 'role': 'support'}, 'reviewer': {'id': 'reviewer', 'tenant': 'north', 'role': 'reviewer'}}

    def user(self, actor):
        if actor not in self.users:
            raise Rejected(401, 'authentication required')
        return self.users[actor]

    def require(self, actor, role):
        user = self.user(actor)
        if user['role'] != role:
            raise Rejected()
        return user

    def text(self, data, key, limit=4096):
        value = data.get(key)
        if not isinstance(value, str):
            raise Rejected(400, 'invalid ' + key)
        try:
            encoded = value.encode('utf-8')
        except UnicodeEncodeError:
            raise Rejected(400, 'invalid UTF-8 in ' + key) from None
        if len(encoded) > limit:
            raise Rejected(400, 'invalid ' + key)
        return value

    def run_python(self, path, stdin=None):
        return subprocess.run([sys.executable, '-I', str(path)], check=True, input=stdin, capture_output=True, text=True, timeout=3).stdout

    def handle(self, method, path, actor, data):
        raise Rejected(404, 'not found')
