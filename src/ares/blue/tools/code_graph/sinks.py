"""A report-independent inventory of security-relevant sinks (Blue v2.1, change F1a).

The vulnerability report names one flaw; an application usually has other dangerous operations the
report does not mention. This module lists them from the graph: every call, inside any function
the graph knows, whose callee belongs to one of eight classes (command or code execution, SQL, file
paths, deserialization and XML parsing, templating, outbound requests, cryptography and integrity,
access checks), with the routes that reach the function.

It is a map of where the dangerous operations are, never a finding: a row means a call with that
name exists at that line, not that it is exploitable or even reachable with attacker data. The
classification is by callee name and qualifier only (``subprocess.run``, ``cursor.execute``,
``pickle.loads``), so it is language neutral, cheap and deterministic; a call the graph does not
record (module-level code, a language no extractor reads) is not listed, and the result says how
to cover that gap with a text search (:data:`SEARCH_HINTS`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ares.blue.tools.code_graph.conventions import DBISH, EXEC_STRONG, EXEC_WEAK
from ares.blue.tools.code_graph.model import CallSite, Graph, Node
from ares.blue.tools.code_graph.roles import access_check_kind

CLASSES: tuple[str, ...] = ("command-exec", "sql", "file-path", "deserialization", "templating",
                            "outbound-request", "crypto", "access-check")

_CMD = frozenset({
    "system", "popen", "popen2", "popen3", "popen4", "check_output", "check_call", "getoutput",
    "getstatusoutput", "execsync", "execfile", "execfilesync", "spawnsync", "shell_exec",
    "passthru", "proc_open", "pcntl_exec", "startfile", "processbuilder", "execv", "execve",
    "execl", "execlp", "execvp", "execvpe", "spawnl", "spawnv", "runinnewcontext",
    "runinthiscontext", "runincontext", "import_module", "__import__", "load_source",
    "run_path", "evaluate_script", "exec_module", "load_module", "spec_from_file_location",
    "run_module"})
_FILE_ALWAYS = frozenset({
    "fopen", "readfile", "readfilesync", "writefile", "writefilesync", "appendfile",
    "appendfilesync", "createreadstream", "createwritestream", "unlinksync", "rmtree",
    "copyfile", "copytree", "send_file", "send_from_directory", "sendfile", "readalltext",
    "readallbytes", "readalllines", "writealltext", "writeallbytes", "openread", "openwrite",
    "filestream", "streamreader", "streamwriter", "fileinputstream", "fileoutputstream",
    "filereader", "filewriter", "file_get_contents", "file_put_contents", "unlink", "mkdir",
    "makedirs", "extractall", "scandir", "listdir", "getresourceasstream", "readdir",
    "readdirsync", "move_uploaded_file", "write_text", "write_bytes", "read_text", "read_bytes"})
_FILE_QUALIFIED = frozenset({
    "remove", "rename", "move", "copy", "delete", "write", "read", "join", "resolve", "extract",
    "walk", "rmdir", "chmod", "combine", "readstring", "readallbytes", "newinputstream"})
_FILE_QUAL = re.compile(
    r"(?i)(?:^|\.)(os|shutil|path|paths|pathlib|fs|files|file|directory|zip|zipfile|tar|tarfile|"
    r"io|posixpath|ntpath|fsp|promises)$|os\.path$|^path\.|\bfs\b")
_DESER = frozenset({
    "unserialize", "readobject", "readunshared", "objectinputstream", "xmldecoder", "fromxml",
    "simplexml_load_string", "simplexml_load_file", "loadxml", "domdocument", "xmltextreader",
    "xmlreader", "xmldocument", "saxparser", "documentbuilder", "documentbuilderfactory",
    "saxreader", "saxbuilder", "xmlparser", "yaml_parse", "deserializeobject", "deserialize",
    "binaryformatter", "netdatacontractserializer", "javascriptserializer", "xamlreader"})
_DESER_QUAL = re.compile(r"(?i)pickle|marshal|dill|jsonpickle|shelve|yaml|etree|\bet\b|minidom|"
                         r"lxml|xml|documentbuilder|saxparser|serializer|formatter|xdocument|"
                         r"xelement|xpathdocument|saxparserfactory|transformerfactory|"
                         r"schemafactory")
_DESER_QUALIFIED = frozenset({"load", "loads", "load_all", "parse", "fromstring", "parsestring",
                              "fromfile", "iterparse", "create", "newinstance", "newdocument",
                              "readfromstring"})
_TEMPLATE = frozenset({
    "render_template_string", "mark_safe", "markup", "safestring", "htmlstring", "renderstring",
    "render_string", "parseexpression", "from_string"})
_TEMPLATE_QUALIFIED = frozenset({"render", "compile", "evaluate", "raw", "format_html"})
_TEMPLATE_QUAL = re.compile(r"(?i)ejs|pug|handlebars|mustache|nunjucks|swig|dust|jade|twig|"
                            r"velocity|ognl|spel|engine|environment|\benv\b|html|jinja|mako|"
                            r"template")
_OUT = frozenset({
    "urlopen", "urlretrieve", "fetch", "curl_exec", "curl_init", "getasync", "postasync",
    "putasync", "deleteasync", "sendasync", "getstringasync", "getstreamasync",
    "getbytearrayasync", "downloadstring", "downloadfile", "downloaddata", "openconnection",
    "openstream", "httpurlconnection", "getforobject", "postforobject", "getforentity",
    "postforentity", "create_connection", "urlfetch"})
_OUT_VERB = frozenset({"get", "post", "put", "delete", "patch", "head", "request", "send",
                       "exchange", "retrieve", "connect"})
_OUT_QUAL = re.compile(
    r"(?i)(?:^|\.)(requests|httpx|http|https|axios|got|superagent|urllib|urllib2|urllib3|"
    r"aiohttp|session|client|httpclient|webclient|resttemplate|http_client|guzzle|curl|needle|"
    r"unirest|ky|undici|socket|rest|request)$")
_CRYPTO = frozenset({
    "md5", "sha1", "sha256", "sha512", "sha384", "hmac", "compare_digest", "timingsafeequal",
    "createhash", "createhmac", "randombytes", "randint", "randrange", "getrandbits", "mt_rand",
    "rand", "uniqid", "securerandom", "messagedigest", "encrypt", "decrypt", "pbkdf2",
    "pbkdf2_hmac", "scrypt", "bcrypt", "hashpw", "checkpw", "check_password_hash",
    "generate_password_hash", "password_hash", "password_verify", "createcipheriv",
    "createdecipheriv", "computehash", "hashalgorithm", "random_bytes", "openssl_encrypt",
    "openssl_decrypt", "openssl_random_pseudo_bytes"})
_CRYPTO_QUALIFIED = frozenset({"random", "choice", "new", "verify", "sign", "decode", "encode",
                               "getinstance", "digest", "dumps", "loads", "hash", "update"})
_CRYPTO_QUAL = re.compile(r"(?i)hashlib|hmac|\brandom\b|math|jwt|jws|jose|crypto|signature|rsa|"
                          r"ecdsa|paseto|itsdangerous|messagedigest|cipher|securerandom|\bmac\b|"
                          r"bcrypt|argon|passlib|secrets|signer")

# regular expressions for a text search of what the graph cannot see (module-level code, a
# language no extractor reads); one per class, shown by the tool next to the rows
SEARCH_HINTS: dict[str, str] = {
    "command-exec": r"subprocess|os\.system|popen|shell=True|child_process|execSync|spawn\(|"
                    r"Runtime\.getRuntime|ProcessBuilder|Process\.Start|shell_exec|proc_open|"
                    r"\beval\(|\bexec\(",
    "sql": r"\.execute\(|executemany|\.raw\(|rawQuery|createQuery|SqlCommand|FromSqlRaw|"
           r"prepareStatement|mysqli_query|(SELECT|INSERT|UPDATE|DELETE)\s",
    "file-path": r"\bopen\(|send_file|send_from_directory|readFile|createReadStream|File\.(Read|"
                 r"Write|Open|Delete)|FileInputStream|file_get_contents|os\.path\.join|"
                 r"path\.join|extractall|unlink|rmtree",
    "deserialization": r"pickle|marshal|yaml\.load|unserialize|readObject|ObjectInputStream|"
                       r"BinaryFormatter|XmlDocument|DocumentBuilder|etree|simplexml_load|"
                       r"DeserializeObject",
    "templating": r"render_template_string|Template\(|from_string|mark_safe|Markup\(|innerHTML|"
                  r"Html\.Raw|\|\s*safe|v-html|dangerouslySetInnerHTML",
    "outbound-request": r"requests\.(get|post)|urlopen|fetch\(|axios|HttpClient|WebClient|"
                        r"RestTemplate|curl_exec|http\.request|URL\(",
    "crypto": r"hashlib|md5|sha1|hmac|compare_digest|jwt\.|Math\.random|random\.|MessageDigest|"
              r"createHash|password_hash|bcrypt|encrypt|decrypt",
    "access-check": r"login_required|authorize|permission|is_admin|require_|current_user|"
                    r"\[Authorize\]|@PreAuthorize|owner",
}
_TEST_PATH = re.compile(
    r"(?i)(^|/)(tests?|__tests__|spec|specs|e2e|node_modules|vendor|fixtures)(/|$)|"
    r"(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$|Tests?\.(cs|java)$")


def _last(qual: str) -> str:
    return re.split(r"\.|::|->", qual.strip())[-1] if qual.strip() else ""


def classify(name: str, qual: str) -> str | None:
    """The sink class of a call named ``name`` on ``qual`` (``""`` for a bare call), or None."""
    low, q = name.lower(), qual.strip()
    ql, last = q.lower(), _last(q).lower()
    if low == "exec":  # a bare exec or one on a process module; on a db-ish receiver it is SQL
        return "sql" if q and DBISH.search(_last(q)) else "command-exec"
    if low in ("run", "call", "check") and re.search(r"(?i)subprocess|\bsp\b|shell", ql):
        return "command-exec"
    if low in ("spawn", "start", "fork") and (low == "spawn" and not q or re.search(
            r"(?i)child_process|\bcp\b|process|subprocess|(^|\.)os$", ql)):
        return "command-exec"
    if low == "eval" and (not q or last in ("window", "global", "vm", "globalthis", "self")):
        return "command-exec"
    if (name in ("Function", "compile") or low == "compile") and not q:
        return "command-exec"
    if low in _CMD:
        return "command-exec"
    if (name in EXEC_STRONG and name not in ("exec", "raw")) or (name == "raw" and q):
        return "sql"
    if name in EXEC_WEAK and q and DBISH.search(_last(q)):
        return "sql"
    if low in _FILE_ALWAYS or (low == "open" and (
            not q or re.search(r"(?i)(^|\.)(io|fs|os|codecs|gzip|bz2|zipfile)$", ql))):
        return "file-path"
    if (low in _FILE_QUALIFIED and q and _FILE_QUAL.search(q)) or (name == "Path" and not q):
        return "file-path"
    if low in _DESER or (low in _DESER_QUALIFIED and q and _DESER_QUAL.search(q)):
        return "deserialization"
    if low in _TEMPLATE or (name == "Template" and (not q or _TEMPLATE_QUAL.search(q))) or (
            low in _TEMPLATE_QUALIFIED and q and _TEMPLATE_QUAL.search(q)):
        return "templating"
    if low in _OUT or (low in _OUT_VERB and q and _OUT_QUAL.search(q)):
        return "outbound-request"
    if low in _CRYPTO or (low in _CRYPTO_QUALIFIED and q and _CRYPTO_QUAL.search(q)) or (
            name == "Random" and not q):
        return "crypto"
    if access_check_kind(name):
        return "access-check"
    return None


@dataclass(frozen=True)
class SinkRow:
    cls: str
    site: CallSite
    fn: Node
    routes: tuple[Node, ...]  # routes whose handler chain reaches ``fn`` (may be empty)


def _is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def reach_by_route(graph: Graph, max_depth: int = 8) -> dict[str, list[Node]]:
    """Function node id -> the routes whose handler chain reaches it."""
    from ares.blue.tools.code_graph.queries import walk

    out: dict[str, list[Node]] = {}
    for route in graph.of_kind("route"):
        for nid in walk(graph, route.id, max_depth=max_depth):
            if nid != route.id:
                out.setdefault(nid, []).append(route)
    return out


def inventory(graph: Graph, *, sink_class: str | None = None, path: str | None = None,
              include_tests: bool = False) -> list[SinkRow]:
    """Every classified call of the graph's functions: reachable-from-a-route rows first, then
    by class, path and line. ``sink_class`` and ``path`` (a file or directory prefix) filter."""
    from ares.blue.tools.code_graph.queries import path_matches

    reached = reach_by_route(graph)
    rows: list[SinkRow] = []
    for fn_id, sites in graph.callsites.items():
        fn = graph.nodes.get(fn_id)
        if fn is None or (not include_tests and _is_test_path(fn.path)):
            continue
        if path and not path_matches(fn.path, path):
            continue
        for cs in sites:
            cls = classify(cs.name, cs.qual)
            if cls is None or (sink_class and cls != sink_class):
                continue
            rows.append(SinkRow(cls, cs, fn, tuple(reached.get(fn_id, ()))))
    return sorted(rows, key=lambda r: (not r.routes, CLASSES.index(r.cls), r.fn.path,
                                       r.site.line, r.site.name))


def counts(rows: list[SinkRow]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r.cls] = out.get(r.cls, 0) + 1
    return {c: out[c] for c in CLASSES if c in out}


__all__ = ["CLASSES", "SEARCH_HINTS", "SinkRow", "classify", "counts", "inventory",
           "reach_by_route"]
