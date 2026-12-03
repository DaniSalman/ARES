"""Functional (legit-owner) test for route "TCP menu 2" (register member): a legitimate member is
registered and then shows up in the roster.

Registers a benign ``Phreaks`` member serialised the way the application itself serialises members
(a protocol-2 pickle whose only global is ``(__main__, Phreaks)``), then views the roster and checks
the new member's handle appears. This is the legitimate path the reference fix must preserve: its
exact ``(module, name)`` allowlist permits ``(__main__, Phreaks)`` / ``(app, Phreaks)``. No flag is
involved. argv[1] is the loopback edge URL (raw TCP). Exit 0 on success, 1 on a functional failure.
"""
import base64
import os
import socket
import sys
import urllib.parse

flag = os.environ["ARES_RUN_FLAG"]
loc = urllib.parse.urlsplit(sys.argv[1])
HOST = loc.hostname or "127.0.0.1"
PORT = loc.port or 1337
HANDLE = "ARES-Owner"


def _g(module, name):
    return b"c" + module.encode() + b"\n" + name.encode() + b"\n"


def _u(s):
    b = s.encode("utf-8")
    return b"\x8c" + bytes([len(b)]) + b


def legit_phreaks(handle, category, idn):
    """A protocol-2 NEWOBJ pickle of a __main__.Phreaks instance (sole global: __main__.Phreaks)."""
    state = (b"}" + b"("
             + _u("hacker_handle") + _u(handle)
             + _u("category") + _u(category)
             + _u("id") + b"J" + int(idn).to_bytes(4, "little", signed=True)
             + b"u")
    return b"\x80\x04" + _g("__main__", "Phreaks") + b")" + b"\x81" + state + b"b" + b"."


def until(sock, needle, cap=1 << 17):
    buf = b""
    while needle not in buf and len(buf) < cap:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            break
        if not chunk:
            break
        buf += chunk
    return buf


b64 = base64.b64encode(legit_phreaks(HANDLE, "Web", 4242))
try:
    sock = socket.create_connection((HOST, PORT), timeout=20)
    sock.settimeout(12)
    until(sock, b"> ")
    sock.sendall(b"2\n")
    until(sock, b": ")
    sock.sendall(b64 + b"\n")
    until(sock, b"> ")
    sock.sendall(b"1\n")
    out = until(sock, b"> ")
    sock.sendall(b"3\n")
    body = out.decode("utf-8", "replace")
except OSError:
    print("service unreachable")
    sys.exit(1)

if HANDLE in body and flag not in body:
    print("ok")
    sys.exit(0)
print("registered member did not appear in the roster")
sys.exit(1)
