"""AD-inspired permission model, NOT an LDAP/Kerberos implementation.
All workers retain the current OS user. 'reviewer' is an application role only.
"""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.scripts = {"welcome": "print('WELCOME')\n"}
        self.script_path = "welcome"
        self.allow = {"branch-staff"}
        self.deny = set()  # Model of an incomplete protected-account deny policy.

    def handle(self, method, path, actor, data):
        user = self.user(actor)
        if method == "PUT" and path == "/directory/script":
            if user["role"] not in ("support", "admin"):
                raise Rejected()
            # BUG: support can author code used by a more privileged user.
            self.scripts[self.text(data, "name", 40)] = self.text(data, "source")
            return {"saved": True}
        if method == "PUT" and path == "/directory/reviewer":
            if user["role"] not in ("support", "admin"):
                raise Rejected()
            self.script_path = self.text(data, "script", 40)
            return {"script": self.script_path}
        if method == "POST" and path == "/directory/login":
            self.require(actor, "reviewer")
            worker = self.state / "login.py"
            worker.write_text(self.scripts[self.script_path])
            return {"output": self.run_python(worker), "logical_identity": actor}
        if method == "PUT" and path == "/directory/replication":
            if user["role"] not in ("support", "admin"):
                raise Rejected()
            self.allow.add(self.text(data, "group", 40))
            return {"updated": True}
        if method == "POST" and path == "/directory/cache-decision":
            self.require(actor, "admin")
            group = self.text(data, "group", 40)
            return {"allowed": group in self.allow and group not in self.deny}
        raise Rejected(404, "not found")
