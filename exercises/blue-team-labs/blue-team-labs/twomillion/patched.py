"""Fix independent authorization and command execution boundaries."""
import re
from core import App, Rejected

class Lab(App):
    def handle(self, method, path, actor, data):
        user = self.user(actor)
        if method == "GET" and path == "/api/me":
            return dict(user)
        if method == "PUT" and path == "/api/profile":
            # Reject forbidden fields before making any state changes.
            if set(data) - {"display_name"}:
                raise Rejected(403, "privileged fields cannot be changed here")
            if "display_name" in data:
                user["display_name"] = self.text(data, "display_name", 80)
            return dict(user)
        if method == "POST" and path == "/api/admin/vpn":
            self.require(actor, "admin")
            name = self.text(data, "username", 32)
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
                raise Rejected(400, "invalid username")
            # No shell is needed to render a VPN fixture. Real wrappers should
            # pass an argv list to a trusted executable, never shell=True.
            return {"output": "VPN:" + name + "\n", "exit": 0}
        raise Rejected(404, "not found")
