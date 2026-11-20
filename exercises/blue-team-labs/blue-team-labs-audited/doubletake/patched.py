"""Separate account state from hash results; eliminate executable helpers.

Credential records are provisioned by the server. Enabled state, bounded input,
well-formed digest data and successful verification are all required. Errors are
not credentials. The fixture's scrypt work factor is for repeatable local tests,
not a production password-policy recommendation; calibrate a maintained verifier
for a real deployment. All displayed passwords are synthetic lab fixtures.

The independent deployment route decodes bounded XZ content in-process. It never
resolves a helper from tenant storage, even if a helper was planted another way.
It does not unpack tar entries or claim to patch an installed Docker daemon."""
import base64
import binascii
import lzma
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from core import App, Rejected

MAX_PASSWORD_BYTES = 1024


def password_bytes(password):
    """Bound work at the verifier itself as well as at the HTTP boundary."""
    if not isinstance(password, str):
        raise ValueError("password must be text")
    raw = password.encode("utf-8")
    if not 1 <= len(raw) <= MAX_PASSWORD_BYTES:
        raise ValueError("password length outside supported range")
    return raw

@dataclass(frozen=True)
class Credential:
    """Server-owned password-login eligibility is separate from the verifier."""
    enabled: bool
    salt: bytes
    digest: bytes


def make_credential(password, *, enabled=True):
    """Provision a synthetic server-owned record; never accept client hash data."""
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    raw = password_bytes(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(raw, salt=salt, n=16384, r=8, p=1)
    return Credential(enabled=enabled, salt=salt, digest=digest)


def verify_password(record, password):
    """No username-specific decisions; a failed verifier never grants access."""
    if (not isinstance(record, Credential) or type(record.enabled) is not bool
            or not isinstance(record.salt, bytes) or len(record.salt) != 16
            or not isinstance(record.digest, bytes) or len(record.digest) != 64):
        return False
    try:
        candidate = hashlib.scrypt(password_bytes(password), salt=record.salt, n=16384, r=8, p=1)
    except (ValueError, MemoryError):
        return False
    if not isinstance(candidate, bytes) or len(candidate) != len(record.digest):
        return False
    matches = hmac.compare_digest(candidate, record.digest)
    return record.enabled and matches


class Lab(App):
    def __init__(self, state):
        super().__init__(state)
        # Synthetic fixtures, not production credentials. In a real application
        # these records come from an authenticated provisioning/storage layer.
        self.accounts = {
            "active-worker": make_credential("Lab-Only-Valid-42!"),
            "second-worker": make_credential("Separate-Lab-Password-73!"),
            "disabled-worker": make_credential("Disabled-But-Correct-51!", enabled=False),
        }
        self.dummy = make_credential(secrets.token_urlsafe(32), enabled=False)

    def handle(self, method, path, actor, data):
        """Route a validated JSON object; reject forbidden actions before side effects."""
        if method == "POST" and path == "/legacy-login":
            account = self.text(data, "account", 40)
            password = self.text(data, "password", 1024)
            record = self.accounts.get(account, self.dummy)
            return {"authenticated": verify_password(record, password)}
        self.user(actor)
        if method == "PUT" and path == "/deploy/helper":
            raise Rejected(403, "deployment cannot overwrite runtime helpers")
        if method == "POST" and path == "/deploy/archive":
            try:
                blob = base64.b64decode(self.text(data, "archive_b64", 32768), validate=True)
                decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=16 * 1024 * 1024)
                content = decoder.decompress(blob, max_length=65537)
                if len(content) > 65536 or not decoder.eof or decoder.unused_data:
                    raise ValueError("invalid or oversized stream")
                output = content.decode("utf-8")
            except (ValueError, binascii.Error, lzma.LZMAError):
                raise Rejected(400, "invalid compressed data") from None
            # Scope is decompression only: no archive extraction/path handling.
            return {"output": output, "engine": "in-process lzma"}
        raise Rejected(404, "not found")
