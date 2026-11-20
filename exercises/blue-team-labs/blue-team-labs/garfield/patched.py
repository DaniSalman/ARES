"""Separate script publishing, attribute assignment, and replication policy."""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.scripts = {"welcome": "print('WELCOME')\n"}
        self.script_path = "welcome"
        self.allow = {"branch-staff"}
        self.deny = {"domain-admins", "domain-controllers", "krbtgt"}

    def handle(self, method, path, actor, data):
        self.user(actor)
        if method == "PUT" and path == "/directory/script":
            self.require(actor, "admin")
            # This surface does not publish code, even for an administrator.
            # Deploy reviewed scripts through a protected release pipeline.
            raise Rejected(403, "script publishing is a deployment operation")
        if method == "PUT" and path == "/directory/reviewer":
            self.require(actor, "admin")
            name = self.text(data, "script", 40)
            if name not in self.scripts:
                raise Rejected(400, "unapproved script")
            self.script_path = name
            return {"script": name}
        if method == "POST" and path == "/directory/login":
            self.require(actor, "reviewer")
            worker = self.state / "login.py"
            worker.write_text(self.scripts[self.script_path])
            return {"output": self.run_python(worker), "logical_identity": actor}
        if method == "PUT" and path == "/directory/replication":
            self.require(actor, "admin")
            group = self.text(data, "group", 40)
            if group in self.deny:
                raise Rejected(403, "protected principals cannot be cached")
            self.allow.add(group)
            return {"updated": True}
        if method == "POST" and path == "/directory/cache-decision":
            self.require(actor, "admin")
            group = self.text(data, "group", 40)
            return {"allowed": group not in self.deny and group in self.allow}
        raise Rejected(404, "not found")
