"""INTENTIONALLY VULNERABLE: stored HTML and executable text exports.

Visitor text is joined into privileged review HTML without encoding. Separately,
client-selected .py exports are interpreted on retrieval. Both are intentional
teaching flaws. Export directories are separated by trusted actor ID to avoid
unrelated collisions with bootstrap/audit files or other users' exports.

The plaintext input stands in for post-decryption/transcription/OCR output.
There is no encryption, OCR or WordPress implementation in this Python model."""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}

    def handle(self, method, path, actor, data):
        """Route requests with the deliberate vulnerabilities described above."""
        if method == "POST" and path == "/messages":
            # This boundary is AFTER decryption/transcription. Neither operation
            # makes attacker-originating content trusted.
            self.messages.append(self.text(data, "transcript"))
            return {"id": len(self.messages) - 1}
        if method == "GET" and path == "/review":
            self.require(actor, "reviewer")
            return ("<!doctype html><title>Review</title>" +
                    "".join("<article>" + m + "</article>" for m in self.messages),
                    "text/html", {})  # BUG: raw markup in privileged UI.
        if method == "POST" and path == "/exports":
            self.user(actor)
            name = self.text(data, "filename", 80)
            # Path traversal blocked, but executable extensions still allowed.
            if "/" in name or "\\" in name or name in ("", ".", ".."):
                raise Rejected(400, "invalid filename")
            directory = self.state / "export-data" / actor
            directory.mkdir(parents=True, exist_ok=True)
            file = directory / name
            file.write_text(self.text(data, "recognized_text"))
            self.saved[(actor, name)] = {"path": file, "owner": actor}
            return {"url": "/saved/" + name}
        if method == "GET" and path.startswith("/saved/"):
            self.user(actor)
            item = self.saved.get((actor, path.removeprefix("/saved/")))
            if item is None or item["owner"] != actor:
                raise Rejected(404, "not found")
            file = item["path"]
            if file.suffix == ".py":
                return {"output": self.run_python(file)}  # BUG: data becomes code.
            return (file.read_text(), "text/plain", {})
        raise Rejected(404, "not found")
