"""Encode on output, store opaque private text artifacts, never execute exports."""
import html
import secrets
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}
        self.private = self.state / "private-exports"
        self.private.mkdir(mode=0o700)

    def handle(self, method, path, actor, data):
        if method == "POST" and path == "/messages":
            self.messages.append(self.text(data, "transcript"))
            return {"id": len(self.messages) - 1}
        if method == "GET" and path == "/review":
            self.require(actor, "reviewer")
            return ("<!doctype html><title>Review</title>" +
                    "".join("<article>" + html.escape(m, quote=True) + "</article>"
                            for m in self.messages), "text/html",
                    {"Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
        if method == "POST" and path == "/exports":
            self.user(actor)
            # The original name is presentation metadata only; never a path.
            self.text(data, "filename", 80)
            text = self.text(data, "recognized_text")
            ident = secrets.token_hex(16)
            file = self.private / (ident + ".txt")
            with file.open("x") as stream:
                stream.write(text)
            self.saved[ident] = {"path": file, "owner": actor}
            return {"url": "/downloads/" + ident}
        if method == "GET" and path.startswith("/downloads/"):
            self.user(actor)
            item = self.saved.get(path.removeprefix("/downloads/"))
            if item is None or item["owner"] != actor:
                raise Rejected(404, "not found")
            return (item["path"].read_text(), "text/plain",
                    {"Content-Disposition": 'attachment; filename="transcript.txt"',
                     "Content-Security-Policy": "sandbox; default-src 'none'"})
        raise Rejected(404, "not found")
