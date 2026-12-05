"""Provision verified ClassMate accounts via the real signup + email-OTP flow.

ClassMate gates token issuance behind email-OTP verification (``AuthController``:
"no tokenization until the otp is verified"), so no agent can obtain an
authenticated session — and therefore cannot reach the object-level endpoints the
loop assesses — until an account exists AND is verified. The sandbox runs a Mailpit
service that captures the OTP mail; this helper drives the genuine flow end to end:

    POST /auth/signup {email,password,fullName}      -> sends a 6-digit SIGNUP OTP
    (read that OTP back from Mailpit's HTTP API)
    POST /auth/verify/verify-otp {mail,otp,otpPurpose:SIGNUP}   -> account verified

It provisions *test accounts* only (operator-supplied credentials); it never
fabricates verification or bypasses the app's own checks. The resulting
credentials are handed to Red as authorized scoping so it can log in and probe
cross-user (IDOR) behaviour.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import httpx

_OTP_RE = re.compile(r"\b(\d{6})\b")


@dataclass(frozen=True)
class Account:
    """A provisioned, verified ClassMate test account."""

    email: str
    password: str
    full_name: str


class ProvisionError(RuntimeError):
    """Raised when an account could not be signed up + verified."""


def _mailpit_latest_otp(
    client: httpx.Client, mail_url: str, to_email: str, *, since_ts: float, deadline: float
) -> str:
    """Poll Mailpit for the newest message to ``to_email`` and extract its 6-digit OTP."""
    base = mail_url.rstrip("/")
    to_email = to_email.lower()
    while time.monotonic() < deadline:
        resp = client.get(f"{base}/api/v1/messages", params={"limit": 50})
        if resp.status_code == 200:
            for msg in resp.json().get("messages", []):
                recipients = [a.get("Address", "").lower() for a in msg.get("To", [])]
                if to_email not in recipients:
                    continue
                full = client.get(f"{base}/api/v1/message/{msg['ID']}")
                if full.status_code != 200:
                    continue
                body = full.json()
                text = f"{body.get('Text', '')}\n{body.get('HTML', '')}\n{msg.get('Subject', '')}"
                found = _OTP_RE.search(text)
                if found:
                    return found.group(1)
        time.sleep(1.0)
    raise ProvisionError(f"no OTP mail for {to_email} arrived in Mailpit before the deadline")


def provision_account(
    backend_url: str,
    mail_url: str,
    account: Account,
    *,
    timeout_s: float = 90.0,
    client: httpx.Client | None = None,
) -> Account:
    """Sign up ``account`` and verify it via the OTP captured in Mailpit."""
    own = client is None
    client = client or httpx.Client(timeout=15.0)
    base = backend_url.rstrip("/")
    try:
        deadline = time.monotonic() + timeout_s
        started = time.time()
        signup = client.post(f"{base}/auth/signup", json={
            "email": account.email, "password": account.password, "fullName": account.full_name})
        # 2xx = created; 409/"already in use" of an UNVERIFIED account still (re)sends an OTP.
        if signup.status_code >= 500:
            raise ProvisionError(
                f"signup for {account.email} failed: {signup.status_code} {signup.text[:200]}")
        otp = _mailpit_latest_otp(client, mail_url, account.email,
                                  since_ts=started, deadline=deadline)
        verify = client.post(f"{base}/auth/verify/verify-otp", json={
            "mail": account.email, "otp": otp, "otpPurpose": "SIGNUP"})
        if verify.status_code >= 400:
            raise ProvisionError(
                f"verify for {account.email} failed: {verify.status_code} {verify.text[:200]}")
        return account
    finally:
        if own:
            client.close()


def provision_accounts(
    backend_url: str, mail_url: str, accounts: tuple[Account, ...], *, timeout_s: float = 90.0
) -> tuple[Account, ...]:
    """Provision several verified accounts (one Mailpit-backed signup each)."""
    with httpx.Client(timeout=15.0) as client:
        return tuple(
            provision_account(backend_url, mail_url, a, timeout_s=timeout_s, client=client)
            for a in accounts
        )
