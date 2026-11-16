"""Reconstruction: trust a member's requested role, then interpolate into a shell."""
import subprocess
from core import App, Rejected

class Lab(App):
    def handle(self, method, path, actor, data):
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
