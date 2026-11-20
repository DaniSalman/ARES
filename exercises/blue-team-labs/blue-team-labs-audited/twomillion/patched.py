"""Two independent boundaries: profile permissions and command interpretation.

The request actor is supplied by the trusted bearer-token harness. Profile input
may change display_name only; validation precedes mutation. The VPN example
renders a string instead of invoking a shell, so validation is not the sole
injection defense. Valid usernames remain usable for the demonstration.

This is not actual VPN provisioning. Real issuance additionally needs target-
account/tenant policy, certificate handling and a trusted provisioning service.
See SOURCE_GUIDE.md and the TwoMillion tests for the defended invariants."""
import re
from core import App, Rejected

class Lab(App):
    def handle(self, method, path, actor, data):
        """Route a validated JSON object; reject forbidden actions before side effects."""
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
