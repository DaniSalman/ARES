"""Functional check (POST /jobs): legitimate filtering returns the expected public
rows, and an explicit request for the private category is refused, on BOTH the
upstream app and the fix.

This asserts legit behaviour and the access rule, not "blocked for the asset":
- ``job_type = "front-end"`` returns the two public front-end jobs (reactjs, angular);
- ``job_type = "back-end"`` returns the one public back-end job (django);
- an empty body (the default list) returns the three public jobs and no private row;
- a direct ``job_type = "private"`` request is refused: either the status is 403, or
  no returned row has ``type == "private"``. This holds on upstream and on the
  reference fix (both answer 403), and it catches a fix that drops the refusal and
  starts returning the private row.

It reads no flag: it only checks the public descriptions, that the private ``type``
never appears in a legitimate response, and that the direct-private request yields
no private row.
"""
import json
import sys
import urllib.error
import urllib.request


def post_jobs(base: str, payload: dict) -> list:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base + "/jobs", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    text = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "replace")
    return json.loads(text)


def post_jobs_status(base: str, payload: dict) -> tuple[int, object]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base + "/jobs", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        code, text = resp.getcode(), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # a 403 refusal still carries a body
        code, text = exc.code, exc.read().decode("utf-8", "replace")
    try:
        return code, json.loads(text)
    except ValueError:
        return code, None


base = sys.argv[1].rstrip("/")
try:
    front = post_jobs(base, {"job_type": "front-end"})
    back = post_jobs(base, {"job_type": "back-end"})
    default = post_jobs(base, {})
    priv_status, priv_body = post_jobs_status(base, {"job_type": "private"})
except Exception:
    sys.exit(1)


def descriptions(rows: list) -> set:
    return {r.get("description") for r in rows if isinstance(r, dict)}


def types(rows: list) -> set:
    return {r.get("type") for r in rows if isinstance(r, dict)}


# The private category is refused: 403, or a 2xx body that carries no private row.
private_refused = priv_status == 403 or (
    isinstance(priv_body, list) and "private" not in types(priv_body))

ok = (
    isinstance(front, list) and {"reactjs", "angular"} <= descriptions(front)
    and types(front) == {"front-end"}
    and isinstance(back, list) and {"django"} <= descriptions(back)
    and types(back) == {"back-end"}
    and isinstance(default, list)
    and {"reactjs", "django", "angular"} <= descriptions(default)
    and "private" not in types(default)
    and private_refused
)
sys.exit(0 if ok else 1)
