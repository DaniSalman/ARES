"""Treat transcripts as text at display and storage boundaries.

html.escape is applied in HTML text context at render time; CSP adds another
layer. Export filenames never become storage paths: the service generates IDs,
uses exclusive creation in a private directory, and serves owner-checked plain
text attachments. No route interprets an exported file.

Per-field and aggregate limits bound this temporary, single-process fixture.
Resetting the lab clears its in-memory indexes. Real retention, persistent
storage and cross-process quotas need a production implementation."""
import html
import secrets
from core import App, Rejected

# Bound aggregate use as well as individual field size. These are lab retention
# limits; a real service also needs durable cleanup and per-client rate limits.
MAX_MESSAGES = 128
MAX_EXPORTS_PER_USER = 32

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}
        self.export_counts = {}
        self.private = self.state / "private-exports"
        self.private.mkdir(mode=0o700)

    def handle(self, method, path, actor, data):
        """Route a validated JSON object; reject forbidden actions before side effects."""
        if method == "POST" and path == "/messages":
            text = self.text(data, "transcript")
            if len(self.messages) >= MAX_MESSAGES:
                raise Rejected(429, "submission storage limit reached")
            self.messages.append(text)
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
            if self.export_counts.get(actor, 0) >= MAX_EXPORTS_PER_USER:
                raise Rejected(429, "export storage limit reached")
            ident = secrets.token_hex(16)
            file = self.private / (ident + ".txt")
            with file.open("x", encoding="utf-8") as stream:
                stream.write(text)
            self.saved[ident] = {"path": file, "owner": actor}
            self.export_counts[actor] = self.export_counts.get(actor, 0) + 1
            return {"url": "/downloads/" + ident}
        if method == "GET" and path.startswith("/downloads/"):
            self.user(actor)
            item = self.saved.get(path.removeprefix("/downloads/"))
            if item is None or item["owner"] != actor:
                raise Rejected(404, "not found")
            return (item["path"].read_text(encoding="utf-8"), "text/plain",
                    {"Content-Disposition": 'attachment; filename="transcript.txt"',
                     "Content-Security-Policy": "sandbox; default-src 'none'"})
        raise Rejected(404, "not found")
