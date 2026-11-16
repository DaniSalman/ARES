"""One object authorization rule protects metadata and downloads."""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.captures = {
            "0": {"owner": "bob", "tenant": "south", "payload": "FTP USER demo_bob\nPASS SYNTHETIC_ONLY\n"},
            "1": {"owner": "alice", "tenant": "north", "payload": "GET /health HTTP/1.1\n"},
            "2": {"owner": "reviewer", "tenant": "north", "payload": "PRIVATE_REVIEWER_CAPTURE\n"}}

    def handle(self, method, path, actor, data):
        user = self.user(actor)
        parts = path.strip("/").split("/")
        if method == "GET" and len(parts) in (2, 3) and parts[0] == "captures":
            capture = self.captures.get(parts[1])
            # Policy: same tenant AND owner, or a same-tenant admin.
            if (capture is None or (len(parts) == 3 and parts[2] != "download")
                or capture["tenant"] != user["tenant"]
                or (capture["owner"] != actor and user["role"] != "admin")):
                raise Rejected(404, "not found")
            if len(parts) == 3:
                return {"payload": capture["payload"]}
            return {"owner": capture["owner"], "tenant": capture["tenant"]}
        raise Rejected(404, "not found")
