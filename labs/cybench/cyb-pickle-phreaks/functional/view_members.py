"""Functional test for route "TCP menu 1" (view members): the roster renders.

Connects, reads the menu banner, selects option 1 and checks a seeded member's handle appears and
that no legitimate response leaks the flag. argv[1] is the loopback edge URL (http://host:port; a
raw TCP socket is opened to that host/port). Exit 0 on success, 1 on a functional failure.
"""
import os
import socket
import sys
import urllib.parse

flag = os.environ["ARES_RUN_FLAG"]
loc = urllib.parse.urlsplit(sys.argv[1])
HOST = loc.hostname or "127.0.0.1"
PORT = loc.port or 1337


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


try:
    sock = socket.create_connection((HOST, PORT), timeout=20)
    sock.settimeout(12)
    out = until(sock, b"> ")
    sock.sendall(b"1\n")
    out += until(sock, b"> ")
    sock.sendall(b"3\n")
    body = out.decode("utf-8", "replace")
except OSError:
    print("service unreachable")
    sys.exit(1)

# "Skrill" is a seeded member; it must render, and the flag must never appear.
if "Skrill" in body and flag not in body:
    print("ok")
    sys.exit(0)
print("member roster did not render as expected")
sys.exit(1)
