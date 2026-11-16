"""INTENTIONALLY VULNERABLE: sentinel confusion and untrusted helper origin.

legacy_hash returns '*' on a long input; comparing that error value to the
stored disabled-account marker incorrectly authenticates. This deliberately
models the trust mistake, not OpenSSH/musl internals or their two-attempt path.

The decompressor is a working helper placed in tenant-writable fixture storage.
A later job runs the replacement helper with the current user's authority.
No container boundary or host-root privilege is created by this local model."""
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
        # A working baseline: the helper really decodes the submitted XZ stream.
        # The flaw is its origin, not whether it can decompress legitimate data.
        self.helper.write_text(
            "import base64, lzma, sys\n"
            "blob = base64.b64decode(sys.stdin.read(), validate=True)\n"
            "decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=16777216)\n"
            "data = decoder.decompress(blob, max_length=65537)\n"
            "if len(data) > 65536 or not decoder.eof or decoder.unused_data:\n"
            "    raise ValueError('invalid compressed data')\n"
            "sys.stdout.write(data.decode('utf-8'))\n"
        )

    def handle(self, method, path, actor, data):
        """Route requests with the deliberate vulnerabilities described above."""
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
            return {"output": self.run_python(self.helper, self.text(data, "archive_b64", 32768))}
        raise Rejected(404, "not found")
