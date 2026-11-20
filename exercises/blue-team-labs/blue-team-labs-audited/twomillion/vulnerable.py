"""INTENTIONALLY VULNERABLE: profile mass assignment followed by shell injection.

Read handle() in request order: a member sets role=admin through /api/profile,
then /api/admin/vpn interpolates the username into shell syntax. Authentication
alone does not authorize role changes. The supplied proof only prints a marker.
This is reconstructed training code, not recovered PHP source. Do not deploy.
Compare patched.py, which removes privileged writes and the shell entirely."""
import subprocess
from core import App, Rejected

class Lab(App):
    def handle(self, method, path, actor, data):
        """Route requests with the deliberate vulnerabilities described above."""
        user = self.user(actor)
        if method == "GET" and path == "/api/me":
            return dict(user)
        if method == "PUT" and path == "/api/profile":
            # BUG: mass assignment crosses the role/tenant boundary.
            for key in ("display_name", "role", "tenant"):
                if key in data:
                    user[key] = data[key]
            return dict(user)
        if method == "POST" and path == "/api/admin/vpn":
            self.require(actor, "admin")
            name = self.text(data, "username", 80)
            # BUG: concatenation makes a data field part of shell grammar.
            result = subprocess.run("printf 'VPN:%s\\n' " + name, shell=True,
                                    capture_output=True, text=True, timeout=3)
            return {"output": result.stdout, "exit": result.returncode}
        raise Rejected(404, "not found")
