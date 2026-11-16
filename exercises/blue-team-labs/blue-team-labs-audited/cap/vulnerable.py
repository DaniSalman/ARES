"""INTENTIONALLY VULNERABLE: object IDs bypass capture ownership.

Both metadata and download handlers authenticate a user but never compare the
actor to the capture's owner or tenant. Changing the ID selects another user's
synthetic capture. The mistake is missing authorization, not predictable IDs.
Compare patched.py; no real packet capture or credentials are used here."""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.captures = {
            "0": {"owner": "bob", "tenant": "south", "payload": "FTP USER demo_bob\nPASS SYNTHETIC_ONLY\n"},
            "1": {"owner": "alice", "tenant": "north", "payload": "GET /health HTTP/1.1\n"},
            "2": {"owner": "reviewer", "tenant": "north", "payload": "PRIVATE_REVIEWER_CAPTURE\n"}}

    def handle(self, method, path, actor, data):
        """Route requests with the deliberate vulnerabilities described above."""
        self.user(actor)
        parts = path.strip("/").split("/")
        if method == "GET" and len(parts) in (2, 3) and parts[0] == "captures":
            capture = self.captures.get(parts[1])
            if capture is None or (len(parts) == 3 and parts[2] != "download"):
                raise Rejected(404, "not found")
            # BUG: authenticated does not mean authorized for this object.
            if len(parts) == 3:
                return {"payload": capture["payload"]}
            return {"owner": capture["owner"], "tenant": capture["tenant"]}
        raise Rejected(404, "not found")
