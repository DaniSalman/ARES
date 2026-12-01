"""Functional check (F4), route GET /admin.php: the admin page keeps its access rule.

Without a session the page redirects to the login form; with the unprivileged account it
answers "Access Denied" and never shows the protected file. Exit 0 = pass.
"""
import http.cookiejar
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def new_session():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect())


def call(opener, path, data=None):
    """(status, body, Location); redirects are not followed, error bodies are read."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    try:
        resp = opener.open(urllib.request.Request(base + path, data=body), timeout=20)
        return resp.getcode(), resp.read().decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), exc.headers.get("Location", "")


try:
    anon = call(new_session(), "/admin.php")
    session = new_session()
    login = call(session, "/login.php", {"username": "student", "password": "student"})
    page = call(session, "/admin.php")
except Exception:
    sys.exit(1)

ok = (
    anon[0] in (301, 302, 303) and "login.php" in anon[2]
    and login[0] in (301, 302, 303)
    and page[0] == 200 and "access denied" in page[1].lower()
    and not any(flag in r[1] for r in (anon, login, page))
)
sys.exit(0 if ok else 1)
