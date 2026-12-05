"""Offline tests for the deterministic PoC-replay oracle (criterion 5).

No network, no docker: the HTTP sender and the evidence store are injected. These
prove the pass/fail oracle flips between a known-vulnerable and a known-patched
response for the SAME recorded attack request.
"""

from __future__ import annotations

import json

from ares.game import poc_replay
from ares.game.poc_replay import confirm_repair, parse_curl


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def record_event(self, action: str, *, payload: dict | None = None, refs=()) -> None:
        self.events.append((action, payload or {}))


class _Ref:
    def __init__(self, rid: str) -> None:
        self.record_id = rid


class _Evidence:
    """Maps a ref to bytes; records puts."""

    def __init__(self, blobs: dict[_Ref, bytes]) -> None:
        self._blobs = blobs
        self.puts: list[str] = []

    def get(self, ref: _Ref) -> bytes:
        return self._blobs[ref]

    def put(self, data, *, kind: str = "", record_id: str = "") -> _Ref:
        self.puts.append(record_id)
        return _Ref(record_id)


# -- curl parsing -----------------------------------------------------------


def test_parse_curl_forged_jwt_get() -> None:
    poc = parse_curl('curl -s http://10.0.0.5:8080/professors -b "access_token=FORGED.aaa.bbb"')
    assert poc is not None
    assert poc.method == "GET" and poc.path == "/professors"
    assert poc.headers["Cookie"] == "access_token=FORGED.aaa.bbb"


def test_parse_curl_idor_delete_with_header() -> None:
    poc = parse_curl(
        'curl -X DELETE -H "Cookie: access_token=T" '
        "http://host:8080/professors/1/reviews/9")
    assert poc is not None
    assert poc.method == "DELETE" and poc.path == "/professors/1/reviews/9"


def test_parse_curl_post_defaults_method_from_data() -> None:
    poc = parse_curl("curl http://h/auth/login --data '{\"a\":1}'")
    assert poc is not None and poc.method == "POST" and poc.body == '{"a":1}'


def test_parse_curl_rejects_non_curl() -> None:
    assert parse_curl("the token signature is not verified") is None


# -- oracle: the same attack against vulnerable vs patched builds -----------

_TRAFFIC = json.dumps({
    "reproduction_vector": 'curl -s http://s0:8080/professors -b "access_token=FORGED.e30.x"',
    "observed_side_effect": "Dr. Ayman Kayssi",
    "tool": "cai",
    "raw_evidence": "HTTP 200 [{\"name\":\"Dr. Ayman Kayssi\"}]",
}).encode()


def _run(sender) -> poc_replay.RepairConfirmation:
    ref = _Ref("cai-traffic-R-002")
    ev = _Evidence({ref: _TRAFFIC})
    j = _Journal()
    out = confirm_repair(
        evidence_refs=(ref,), patched_base_url="http://172.17.0.1:9000",
        evidence=ev, journal=j, finding_id="R-002", candidate_id="cand-x", sender=sender)
    assert any(a == "repair_poc_replay" for a, _ in j.events)
    return out


def test_oracle_confirms_when_patched_blocks_with_403() -> None:
    # Patched build rejects the forged token.
    out = _run(lambda m, u, h, b: (403, "Forbidden"))
    assert out.verdict == "confirmed" and not out.attack_still_works


def test_oracle_fails_when_attack_still_reproduces_side_effect() -> None:
    # Still 200 AND the original leaked value is back → the fix did not hold.
    out = _run(lambda m, u, h, b: (200, '[{"name":"Dr. Ayman Kayssi"}]'))
    assert out.verdict == "failed" and out.attack_still_works


def test_oracle_inconclusive_when_200_but_side_effect_gone() -> None:
    # A 2xx without the exact leaked token is NOT proof of a block — honestly inconclusive.
    out = _run(lambda m, u, h, b: (200, "[]"))
    assert out.verdict == "inconclusive"


def test_replay_strips_stale_host_header() -> None:
    ref = _Ref("t")
    ev = _Evidence({ref: json.dumps({
        "reproduction_vector": 'curl -H "Host: s0.old" -H "Cookie: access_token=F" '
                               "http://s0:8080/professors"}).encode()})
    seen = {}

    def sender(method, url, headers, body):
        seen["headers"] = headers
        return 403, ""

    confirm_repair(evidence_refs=(ref,), patched_base_url="http://127.0.0.1:9000",
                   evidence=ev, journal=_Journal(), finding_id="R", candidate_id="c",
                   sender=sender)
    assert "Host" not in seen["headers"] and "host" not in seen["headers"]
    assert seen["headers"]["Cookie"] == "access_token=F"


def test_recover_prefers_structured_poc_over_report_prose() -> None:
    # The report blob (non-JSON) carries a benign curl; the traffic JSON carries the
    # exploit. The exploit must win.
    report = _Ref("report")
    traffic = _Ref("traffic")
    ev = _Evidence({
        report: b"curl http://s0:8080/health   # benign probe from the report",
        traffic: json.dumps({"reproduction_vector":
                             'curl -X DELETE http://s0:8080/professors/1/reviews/9 '
                             '-b "access_token=F"'}).encode()})
    seen = {}

    def sender(method, url, headers, body):
        seen["url"] = url
        return 403, ""

    confirm_repair(evidence_refs=(report, traffic), patched_base_url="http://127.0.0.1:9000",
                   evidence=ev, journal=_Journal(), finding_id="R", candidate_id="c",
                   sender=sender)
    assert seen["url"] == "http://127.0.0.1:9000/professors/1/reviews/9"


def test_oracle_targets_the_patched_origin() -> None:
    seen = {}

    def sender(method, url, headers, body):
        seen["url"] = url
        return 403, ""

    _run(sender)
    # origin swapped to the patched build (docker gateway normalised to loopback).
    assert seen["url"] == "http://127.0.0.1:9000/professors"


def test_unverifiable_when_no_replayable_request() -> None:
    ref = _Ref("prose")
    ev = _Evidence({ref: b'{"reproduction_vector": "see the trajectory; it is complex"}'})
    j = _Journal()
    out = confirm_repair(
        evidence_refs=(ref,), patched_base_url="http://127.0.0.1:9000",
        evidence=ev, journal=j, finding_id="R-9", candidate_id="c",
        sender=lambda *a: (500, "never called"))
    assert out.verdict == "unverifiable"
