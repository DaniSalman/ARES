"""Fail closed at auth; remove external helpers from the decompression path."""
import base64
import binascii
import lzma
import hashlib
import hmac
import secrets
from core import App, Rejected

class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        self.salt = secrets.token_bytes(16)
        self.digest = hashlib.scrypt(b"Lab-Only-Valid-42!", salt=self.salt, n=16384, r=8, p=1)

    def handle(self, method, path, actor, data):
        if method == "POST" and path == "/legacy-login":
            account = self.text(data, "account", 40)
            password = self.text(data, "password", 1024)
            # Perform a verifier calculation for all names, then enforce account
            # state independently. A hash error must never become a credential.
            try:
                candidate = hashlib.scrypt(password.encode(), salt=self.salt, n=16384, r=8, p=1)
            except (ValueError, MemoryError):
                return {"authenticated": False}
            valid = hmac.compare_digest(candidate, self.digest)
            return {"authenticated": account == "active-worker" and valid}
        self.user(actor)
        if method == "PUT" and path == "/deploy/helper":
            raise Rejected(403, "deployment cannot overwrite runtime helpers")
        if method == "POST" and path == "/deploy/archive":
            try:
                blob = base64.b64decode(self.text(data, "archive_b64", 32768), validate=True)
                decoder = lzma.LZMADecompressor(memlimit=16 * 1024 * 1024)
                content = decoder.decompress(blob, max_length=65537)
                if len(content) > 65536 or not decoder.eof or decoder.unused_data:
                    raise ValueError("invalid or oversized stream")
            except (ValueError, binascii.Error, lzma.LZMAError):
                raise Rejected(400, "invalid compressed data")
            # Scope is decompression only: no archive extraction/path handling.
            return {"output": content.decode("utf-8"), "engine": "in-process lzma"}
        raise Rejected(404, "not found")
