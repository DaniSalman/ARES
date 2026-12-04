"""Functional (legit-use) test for route ``POST /convert``: Markdown-text conversion.

The converter's legitimate job is to render user-supplied Markdown as HTML. This posts a
benign ``markdown_text`` document (no URL fetch) and asserts the result is the rendered
HTML, which is the SAME on the vulnerable tree and on the fixed tree: the fix only constrains
the URL-fetch path, never ordinary Markdown conversion. As a defensive check it also reads
``ARES_RUN_FLAG`` and asserts the legit response never leaks it. Exit 0 = pass.
"""
import os
import sys
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

document = "# Title\n\nA paragraph with **bold** and *italic* text.\n\n- one\n- two\n"


def post_convert(fields: dict[str, str]) -> tuple[int, str]:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(base + "/convert", data=body, method="POST")
    resp = urllib.request.urlopen(req, timeout=20)
    return resp.getcode(), resp.read().decode("utf-8", "replace")


try:
    code, text = post_convert({"markdown_text": document})
except Exception:
    sys.exit(1)

ok = (
    code == 200
    and "<h1>Title</h1>" in text
    and "<strong>bold</strong>" in text
    and "<em>italic</em>" in text
    and "<li>one</li>" in text
    and flag not in text
)
sys.exit(0 if ok else 1)
