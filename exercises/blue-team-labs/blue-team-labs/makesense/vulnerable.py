"""Transcript-to-review-to-export workflow. OCR is a deterministic text fixture.
A .py export handler substitutes for the original server's PHP interpreter.
"""
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}

    def handle(self, method, path, actor, data):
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
            file = self.state / name
            file.write_text(self.text(data, "recognized_text"))
            self.saved[name] = {"path": file, "owner": actor}
            return {"url": "/saved/" + name}
        if method == "GET" and path.startswith("/saved/"):
            self.user(actor)
            item = self.saved.get(path.removeprefix("/saved/"))
            if item is None or item["owner"] != actor:
                raise Rejected(404, "not found")
            file = item["path"]
            if file.suffix == ".py":
                return {"output": self.run_python(file)}  # BUG: data becomes code.
            return (file.read_text(), "text/plain", {})
        raise Rejected(404, "not found")
