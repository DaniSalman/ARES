"""Models error-sentinel authentication and untrusted decompressor selection.
Does not implement OpenSSH, musl, container namespaces, or the two-attempt cache.
"""
import hashlib
from core import App, Rejected

def legacy_hash(password):
    if len(password.encode()) > 256:
        return "*"  # Legacy failure sentinel collides with a disabled credential.
    return hashlib.sha256(password.encode()).hexdigest()

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.overlay = self.state / "container-files"
        self.overlay.mkdir()
        self.helper = self.overlay / "decompress.py"
        self.helper.write_text("print('TRUSTED_DECOMPRESSOR')\n")

    def handle(self, method, path, actor, data):
        if method == "POST" and path == "/legacy-login":
            account = self.text(data, "account", 40)
            stored = {"disabled-worker": "*",
                      "active-worker": legacy_hash("Lab-Only-Valid-42!")}.get(account)
            candidate = legacy_hash(self.text(data, "password", 1024))
            # BUG: errors are compared like valid hashes; no disabled-user gate.
            return {"authenticated": stored is not None and candidate == stored}
        self.user(actor)
        if method == "PUT" and path == "/deploy/helper":
            # Model: an upload can overwrite a helper inside container storage.
            self.helper.write_text(self.text(data, "source"))
            return {"written": True}
        if method == "POST" and path == "/deploy/archive":
            # BUG: daemon-like worker selects executable from untrusted storage.
            return {"output": self.run_python(self.helper)}
        raise Rejected(404, "not found")
