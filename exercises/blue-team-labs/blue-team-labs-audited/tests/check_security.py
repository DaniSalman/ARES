#!/usr/bin/env python3
"""Offline semantic review, not a reproduction runner.
No HTTP servers, shells, bytecode poisoning, AD, SSH, or browser execution.
Commands/network are blocked. Vulnerable sinks are only inspected/intercepted.
Use -O as well: unittest assertions and explicit checks stay enabled.
"""
import argparse
import ast
import base64
import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import io
import http.server
from email.message import Message
import json
import lzma
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from core import Rejected, RequestBudget

class ExecutionBlocked(RuntimeError):
    pass


def blocked(*args, **kwargs):
    raise ExecutionBlocked('OS process or network use is forbidden in this review')


@contextlib.contextmanager
def no_external_execution():
    with contextlib.ExitStack() as stack:
        for name in ('run', 'Popen', 'call', 'check_call', 'check_output'):
            stack.enter_context(mock.patch.object(subprocess, name, blocked))
        for name in ('system', 'popen', 'fork', 'forkpty'):
            if hasattr(os, name):
                stack.enter_context(mock.patch.object(os, name, blocked))
        for name in dir(os):
            if name.startswith(('exec', 'spawn', 'posix_spawn')) and callable(getattr(os, name)):
                stack.enter_context(mock.patch.object(os, name, blocked))
        stack.enter_context(mock.patch.object(socket, 'socket', blocked))
        stack.enter_context(mock.patch.object(socket, 'create_connection', blocked))
        yield


serial = 0

def load(lab, variant='patched', replace=None):
    """Only reviewed, local fixture modules; never load the server or shell scripts."""
    global serial
    source = ROOT / lab / (variant + '.py')
    text = source.read_text()
    if replace:
        old, new = replace
        if text.count(old) != 1:
            raise ValueError('mutation no longer matches exactly one source location')
        text = text.replace(old, new)
    serial += 1
    name = '_review_' + lab + '_' + str(serial)
    mod = types.ModuleType(name)
    mod.__file__ = str(source)
    sys.modules[name] = mod  # Needed by dataclasses while evaluating annotations.
    exec(compile(text, str(source), 'exec'), mod.__dict__)
    return mod


class Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.text = []
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
    def handle_data(self, text):
        self.text.append(text)


class SecurityChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='patch-review-')
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def app(self, lab, variant='patched', replace=None):
        # Every fixture's files stay in its own temporary subdirectory.
        state = self.state / ('fixture-' + secrets.token_hex(5))
        state.mkdir(mode=0o700)
        mod = load(lab, variant, replace)
        return mod, mod.Lab(state)

    def rejected(self, status, fn, *args):
        with self.assertRaises(Rejected) as caught:
            fn(*args)
        self.assertEqual(caught.exception.status, status)

    def test_execution_guard_is_live(self):
        for fn in (subprocess.run, os.system, socket.socket, socket.create_connection):
            with self.subTest(function=fn.__name__):
                with self.assertRaises(ExecutionBlocked):
                    fn('not-executed')

    def test_twomillion_mass_assignment_and_atomicity(self):
        _, app = self.app('twomillion')
        for key in ('role', 'tenant', 'id', 'is_admin', '__class__', 'profile.role'):
            for value in ('admin', True, 1, None, {'role': 'admin'}, ['admin']):
                with self.subTest(key=key, value=value):
                    before = copy.deepcopy(app.users)
                    self.rejected(403, app.handle, 'PUT', '/api/profile', 'alice',
                                  {'display_name': 'changed', key: value})
                    self.assertEqual(app.users, before)
        result = app.handle('PUT', '/api/profile', 'alice', {'display_name': 'Alice Updated'})
        self.assertEqual(result['display_name'], 'Alice Updated')
        self.assertEqual(result['role'], 'member')

    def test_twomillion_command_sink_absent_and_positive_controls(self):
        _, app = self.app('twomillion')
        # Global process guard means even normal successful rendering cannot run a shell.
        for name in ('alice', 'A_0-z', '-name', 'x' * 32):
            with self.subTest(valid=name):
                self.assertEqual(app.handle('POST', '/api/admin/vpn', 'admin', {'username': name}),
                                 {'output': 'VPN:' + name + '\n', 'exit': 0})
        for name in ('alice; printf MARKER', '$(printf MARKER)', '`printf MARKER`',
                     'x\ny', 'x|y', 'x&&y', 'x>file', 'x y', 'é', '', 'x' * 33,
                     None, True, 42, ['alice'], {'username': 'alice'}):
            with self.subTest(invalid=name):
                self.rejected(400, app.handle, 'POST', '/api/admin/vpn', 'admin', {'username': name})
        for actor in ('alice', 'bob', 'support', 'reviewer'):
            with self.subTest(actor=actor):
                self.rejected(403, app.handle, 'POST', '/api/admin/vpn', actor, {'username': 'alice'})
        self.rejected(401, app.handle, 'POST', '/api/admin/vpn', None, {'username': 'alice'})

    def test_twomillion_vulnerable_sink_reachable_but_not_executed(self):
        _, app = self.app('twomillion', 'vulnerable')
        app.handle('PUT', '/api/profile', 'alice', {'role': 'admin'})
        calls = []
        def intercept(command, **kwargs):
            calls.append((command, kwargs))
            raise ExecutionBlocked('shell sink intercepted')
        with mock.patch.object(subprocess, 'run', intercept):
            with self.assertRaises(ExecutionBlocked):
                app.handle('POST', '/api/admin/vpn', 'alice', {'username': 'alice; printf MARKER'})
        self.assertEqual(len(calls), 1)
        self.assertIn('; printf MARKER', calls[0][0])
        self.assertIs(calls[0][1]['shell'], True)

    def test_cap_exhaustive_fixture_authorization_matrix(self):
        _, app = self.app('cap')
        expected = {'alice': {'1'}, 'bob': {'0'}, 'admin': {'1', '2'},
                    'reviewer': {'2'}, 'support': set(), None: set()}
        for actor, ids in expected.items():
            for ident in ('0', '1', '2', '999'):
                for suffix in ('', '/download'):
                    with self.subTest(actor=actor, ident=ident, suffix=suffix):
                        route = '/captures/' + ident + suffix
                        if ident in ids:
                            self.assertIsInstance(app.handle('GET', route, actor, {}), dict)
                        else:
                            self.rejected(401 if actor is None else 404, app.handle, 'GET', route, actor, {})
        for path in ('/captures/0/extra', '/captures/0/download/extra', '/captures/%30',
                     '/captures/../0', '/captures//0'):
            with self.subTest(path=path):
                self.rejected(404, app.handle, 'GET', path, 'alice', {})

    def test_cap_vulnerable_counterpart_exposes_other_owner(self):
        _, app = self.app('cap', 'vulnerable')
        self.assertIn('SYNTHETIC_ONLY', app.handle('GET', '/captures/0/download', 'alice', {})['payload'])

    def test_makesense_context_encoding_is_general(self):
        _, app = self.app('makesense')
        corpus = ['<script>title="MARKER"</script>', '</article><img src=x onerror="MARKER">',
                  '<svg onload="MARKER"></svg>', '<iframe srcdoc="&lt;script&gt;"></iframe>',
                  '&lt;img src=x onerror=MARKER&gt;', '<!-- x -->', '<style>body{display:none}</style>',
                  '<a href="javascript:MARKER">x</a>', 'plain & "quoted" <text>', 'مرحبا 😀']
        for text in corpus:
            app.handle('POST', '/messages', None, {'transcript': text})
        body, content_type, headers = app.handle('GET', '/review', 'reviewer', {})
        doc = Tags(); doc.feed(body)
        self.assertEqual(content_type, 'text/html')
        self.assertEqual([tag for tag, attrs in doc.tags], ['title'] + ['article'] * len(corpus))
        self.assertEqual(doc.text, ['Review'] + corpus)
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.rejected(403, app.handle, 'GET', '/review', 'alice', {})

    def test_makesense_vulnerable_html_sink_exists_no_browser(self):
        _, app = self.app('makesense', 'vulnerable')
        app.handle('POST', '/messages', None, {'transcript': '<script>MARKER</script>'})
        doc = Tags(); doc.feed(app.handle('GET', '/review', 'reviewer', {})[0])
        self.assertIn('script', [t for t, a in doc.tags])

    def test_makesense_filenames_are_metadata_and_exports_never_execute(self):
        _, app = self.app('makesense')
        text = 'print("SHOULD_REMAIN_TEXT")\n'
        for name in ('proof.py', 'proof.php', '../../escape.py', '/absolute.py', 'a\\b.py',
                     '.htaccess', 'x.PY', 'x.py.txt', '名字.txt', 'x\x00.py'):
            with self.subTest(filename=name):
                result = app.handle('POST', '/exports', 'alice', {'filename': name, 'recognized_text': text})
                url = result['url']; self.assertTrue(url.startswith('/downloads/'))
                self.assertNotIn(name, url)
                body, kind, headers = app.handle('GET', url, 'alice', {})
                self.assertEqual(body, text)
                self.assertEqual(kind, 'text/plain')
                self.assertEqual(headers['Content-Disposition'], 'attachment; filename="transcript.txt"')
                self.rejected(404, app.handle, 'GET', url, 'bob', {})
        self.assertEqual(len(list(app.private.iterdir())), 10)
        for path in app.private.iterdir():
            self.assertEqual(path.suffix, '.txt')
            self.assertEqual(path.parent, app.private)
        self.rejected(404, app.handle, 'GET', '/saved/proof.py', 'alice', {})

    def test_makesense_vulnerable_export_sink_intercepted(self):
        _, app = self.app('makesense', 'vulnerable')
        route = app.handle('POST', '/exports', 'alice', {'filename': 'proof.py', 'recognized_text': 'print("MARKER")'})['url']
        with mock.patch.object(app, 'run_python', side_effect=ExecutionBlocked) as sink:
            with self.assertRaises(ExecutionBlocked):
                app.handle('GET', route, 'alice', {})
        self.assertEqual(sink.call_count, 1)
        self.assertEqual(sink.call_args.args[0].read_text(), 'print("MARKER")')

    def test_vulnerable_export_fixture_does_not_overwrite_control_files(self):
        _, app = self.app('makesense', 'vulnerable')
        control = app.state / 'bootstrap.json'
        control.write_text('KEEP_CONTROL_FILE')
        for actor in ('alice', 'bob'):
            route = app.handle('POST', '/exports', actor,
                               {'filename': 'bootstrap.json', 'recognized_text': actor})['url']
            self.assertEqual(app.handle('GET', route, actor, {})[0], actor)
        self.assertEqual(control.read_text(), 'KEEP_CONTROL_FILE')
        self.assertEqual(app.handle('GET', route, 'alice', {})[0], 'alice')

    def test_garfield_script_mutations_cannot_reach_reviewer(self):
        _, app = self.app('garfield')
        before = dict(app.actions)
        for actor in ('support', 'alice', 'bob', 'reviewer', 'admin'):
            for name in ('welcome', 'replacement', '../welcome'):
                with self.subTest(actor=actor, name=name):
                    self.rejected(403, app.handle, 'PUT', '/directory/script', actor,
                                  {'name': name, 'source': 'print("UNAPPROVED")'})
                    self.assertEqual(dict(app.actions), before)
        for actor in ('support', 'alice', 'bob', 'reviewer'):
            self.rejected(403, app.handle, 'PUT', '/directory/reviewer', actor, {'script': 'welcome'})
        app.handle('PUT', '/directory/reviewer', 'admin', {'script': 'welcome'})
        for name in ('../welcome', 'welcome.py', 'replacement', '/tmp/payload.py'):
            self.rejected(400, app.handle, 'PUT', '/directory/reviewer', 'admin', {'script': name})
        # The patched route no longer uses a worker at all.
        with mock.patch.object(app, 'run_python', side_effect=ExecutionBlocked) as sink:
            self.assertEqual(app.handle('POST', '/directory/login', 'reviewer', {})['output'], 'WELCOME\n')
            sink.assert_not_called()
        self.assertFalse((app.state / 'login.py').exists())

    def test_garfield_model_deny_precedes_allow(self):
        _, app = self.app('garfield')
        for actor in ('support', 'alice', 'reviewer'):
            self.rejected(403, app.handle, 'PUT', '/directory/replication', actor, {'group': 'domain-admins'})
        for group in app.deny:
            with self.subTest(group=group):
                self.rejected(403, app.handle, 'PUT', '/directory/replication', 'admin', {'group': group})
                app.allow.add(group)  # Model an already-corrupt allow list.
                self.assertIs(app.handle('POST', '/directory/cache-decision', 'admin', {'group': group})['allowed'], False)
        self.assertIs(app.handle('POST', '/directory/cache-decision', 'admin', {'group': 'branch-staff'})['allowed'], True)
        # This remains a policy model, not the AD access-check engine.

    def test_garfield_nested_membership_and_unknown_ids_fail_closed(self):
        _, app = self.app('garfield')
        for group in ('domain-admins', 'nested-admins', 'mixed-staff'):
            with self.subTest(group=group):
                self.rejected(403, app.handle, 'PUT', '/directory/replication', 'admin', {'group': group})
                app.allow.add(group)
                self.assertIs(app.handle('POST', '/directory/cache-decision', 'admin', {'group': group})['allowed'], False)
        self.assertIs(app.handle('POST', '/directory/cache-decision', 'admin', {'principal': 'privileged-user'})['allowed'], False)
        self.assertIs(app.handle('POST', '/directory/cache-decision', 'admin', {'principal': 'branch-user'})['allowed'], True)
        for unknown in ('DOMAIN-ADMINS', 'domain-admins ', 'invented-group'):
            with self.subTest(unknown=unknown):
                self.rejected(400, app.handle, 'PUT', '/directory/replication', 'admin', {'group': unknown})
        self.rejected(400, app.handle, 'POST', '/directory/cache-decision', 'admin',
                      {'principal': 'branch-user', 'group': 'branch-staff'})
        self.rejected(400, app.handle, 'POST', '/directory/cache-decision', 'admin',
                      {'principal': 'branch-user', 'memberships': ['branch-staff']})
        self.rejected(404, app.handle, 'POST', '/directory/cache-decision', 'admin', {'principal': 'invented-user'})
        # Defensive graph behavior is tested by trusted fixture construction,
        # not by exposing graph writes through the request API.
        app.groups = {'a': frozenset({'b'}), 'b': frozenset({'a', 'domain-admins'}), 'domain-admins': frozenset()}
        self.assertEqual(app.memberships({'a'}), {'a', 'b', 'domain-admins'})
        self.assertIs(app.eligible(app.memberships({'a'})), False)

    def test_garfield_vulnerable_delegation_reaches_sink_only(self):
        _, app = self.app('garfield', 'vulnerable')
        app.handle('PUT', '/directory/script', 'support', {'name': 'other', 'source': 'print("MARKER")'})
        app.handle('PUT', '/directory/reviewer', 'support', {'script': 'other'})
        with mock.patch.object(app, 'run_python', side_effect=ExecutionBlocked) as sink:
            with self.assertRaises(ExecutionBlocked):
                app.handle('POST', '/directory/login', 'reviewer', {})
        self.assertEqual(sink.call_args.args[0].read_text(), 'print("MARKER")')

    def test_doubletake_generic_credentials_and_account_state(self):
        mod, app = self.app('doubletake')
        for account, password, expected in (
                ('active-worker', 'Lab-Only-Valid-42!', True),
                ('second-worker', 'Separate-Lab-Password-73!', True),
                ('second-worker', 'Lab-Only-Valid-42!', False),
                ('disabled-worker', 'Disabled-But-Correct-51!', False),
                ('unknown', 'Lab-Only-Valid-42!', False)):
            with self.subTest(account=account, correct=expected):
                self.assertIs(app.handle('POST', '/legacy-login', None,
                                        {'account': account, 'password': password})['authenticated'], expected)
        # Renaming an account must not change its authentication policy.
        app.accounts['renamed-active'] = app.accounts.pop('active-worker')
        self.assertIs(app.handle('POST', '/legacy-login', None,
                                {'account': 'renamed-active', 'password': 'Lab-Only-Valid-42!'})['authenticated'], True)
        app.accounts['renamed-active'] = dataclasses.replace(app.accounts['renamed-active'], enabled=False)
        self.assertIs(app.handle('POST', '/legacy-login', None,
                                {'account': 'renamed-active', 'password': 'Lab-Only-Valid-42!'})['authenticated'], False)
        for count in (0, 1, 255, 256, 257, 300, 1024):
            for account in ('disabled-worker', 'second-worker', 'unknown'):
                with self.subTest(account=account, bytes=count):
                    self.assertIs(app.handle('POST', '/legacy-login', None,
                                            {'account': account, 'password': 'A' * count})['authenticated'], False)

    def test_doubletake_verifier_errors_and_sentinels_fail_closed(self):
        mod, app = self.app('doubletake')
        record = app.accounts['active-worker']
        for exc in (ValueError('hash failed'), MemoryError('allocation failed')):
            with self.subTest(exception=type(exc).__name__):
                with mock.patch.object(mod.hashlib, 'scrypt', side_effect=exc):
                    self.assertIs(mod.verify_password(record, 'anything'), False)
        for result in (None, '*', b'*', b'', record.digest[:-1]):
            with self.subTest(result_type=type(result).__name__):
                with mock.patch.object(mod.hashlib, 'scrypt', return_value=result):
                    self.assertIs(mod.verify_password(record, 'anything'), False)
        for malformed in (None, '*', {'enabled': True}, dataclasses.replace(record, digest=b'*')):
            with self.subTest(record_type=type(malformed).__name__):
                self.assertIs(mod.verify_password(malformed, 'anything'), False)

    def test_doubletake_vulnerable_sentinel_is_reachable(self):
        _, app = self.app('doubletake', 'vulnerable')
        for n in (255, 256, 257, 300):
            with self.subTest(length=n):
                self.assertIs(app.handle('POST', '/legacy-login', None,
                                        {'account': 'disabled-worker', 'password': 'A' * n})['authenticated'], n > 256)

    def test_doubletake_decompressor_independent_of_untrusted_helper(self):
        _, app = self.app('doubletake')
        # Simulates a planted helper via ANOTHER path; blocking /deploy/helper
        # alone is not enough. The fixed decoder must never consult this file.
        overlay = app.state / 'container-files'; overlay.mkdir()
        helper = overlay / 'decompress.py'; helper.write_text('UNTRUSTED_DATA_NOT_EXECUTED')
        app.helper = helper
        self.rejected(403, app.handle, 'PUT', '/deploy/helper', 'alice', {'source': 'anything'})
        with mock.patch.object(app, 'run_python', side_effect=ExecutionBlocked) as sink:
            blob = base64.b64encode(lzma.compress(b'VALID_PAYLOAD', preset=0)).decode()
            self.assertEqual(app.handle('POST', '/deploy/archive', 'alice', {'archive_b64': blob})['output'], 'VALID_PAYLOAD')
            sink.assert_not_called()
        self.assertEqual(helper.read_text(), 'UNTRUSTED_DATA_NOT_EXECUTED')

    def test_doubletake_compression_boundaries(self):
        _, app = self.app('doubletake')
        def encoded(data):return base64.b64encode(data).decode()
        for size in (0, 1, 65535, 65536):
            with self.subTest(valid_size=size):
                blob = encoded(lzma.compress(b'A' * size, preset=0))
                self.assertEqual(len(app.handle('POST', '/deploy/archive', 'alice', {'archive_b64': blob})['output']), size)
        one = lzma.compress(b'normal', preset=0)
        invalid = ['not base64!', '', encoded(b'random'), encoded(one[:-1]), encoded(one + b'extra'),
                   encoded(one + one), encoded(lzma.compress(b'A' * 65537, preset=0)),
                   encoded(lzma.compress(b'\xff', preset=0)),
                   encoded(lzma.compress(b'x', format=lzma.FORMAT_ALONE, preset=0))]
        for i, blob in enumerate(invalid):
            with self.subTest(invalid_case=i):
                self.rejected(400, app.handle, 'POST', '/deploy/archive', 'alice', {'archive_b64': blob})
        self.rejected(401, app.handle, 'POST', '/deploy/archive', None, {'archive_b64': encoded(one)})

    def test_doubletake_vulnerable_helper_selection_intercepted(self):
        _, app = self.app('doubletake', 'vulnerable')
        # Parse trusted helper to check syntax, but never execute it.
        ast.parse(app.helper.read_text())
        app.handle('PUT', '/deploy/helper', 'alice', {'source': 'print("MARKER")'})
        with mock.patch.object(app, 'run_python', side_effect=ExecutionBlocked) as sink:
            with self.assertRaises(ExecutionBlocked):
                app.handle('POST', '/deploy/archive', 'alice', {'archive_b64': 'fixture-data'})
        self.assertEqual(sink.call_args.args, (app.helper, 'fixture-data'))
        self.assertEqual(app.helper.read_text(), 'print("MARKER")')

    def test_odori_exact_verified_bytes_no_cache_import(self):
        mod = load('odori')
        raw = (ROOT / 'odori/helper.py').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), mod.EXPECTED_SHA256)
        source = self.state / 'helper.py'; source.write_bytes(raw)
        cache = self.state / '__pycache__'; cache.mkdir()
        # Deliberately invalid bytes: no cache is compiled or executed here.
        (cache / 'helper.cpython-313.pyc').write_bytes(b'NOT_EXECUTABLE_CACHE')
        with mock.patch.object(importlib.util, 'spec_from_file_location', side_effect=ExecutionBlocked):
            namespace = mod.load_verified_helper(self.state)
            self.assertEqual(namespace['archive_label'](), 'CACHE_GOOD')
        # If source changes between reads, there must NOT be a second read.
        with mock.patch.object(mod, 'read_source_file', side_effect=[raw, b'changed']) as reads:
            self.assertEqual(mod.load_verified_helper(self.state)['archive_label'](), 'CACHE_GOOD')
            self.assertEqual(reads.call_count, 1)

    def test_odori_permissions_links_and_oversized_source_refused(self):
        mod = load('odori')
        raw = (ROOT / 'odori/helper.py').read_bytes()
        source = self.state / 'helper.py'; source.write_bytes(raw)
        source.chmod(0o600)
        cache = self.state / '__pycache__'; cache.mkdir(mode=0o700)
        for target in (source, cache, self.state):
            with self.subTest(writable=target.name):
                original = target.stat().st_mode & 0o777
                target.chmod(original | 0o022)
                try:
                    with self.assertRaisesRegex(ValueError, 'unsafe deployment'):
                        mod.load_verified_helper(self.state)
                finally:
                    target.chmod(original)
        source.unlink(); source.symlink_to(ROOT / 'odori/helper.py')
        with self.assertRaisesRegex(ValueError, 'safely open'):
            mod.load_verified_helper(self.state)
        source.unlink(); source.write_bytes(b'x' * (mod.MAX_SOURCE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'too large'):
            mod.load_verified_helper(self.state)
        source.unlink(); source.mkdir()
        with self.assertRaises(ValueError):
            mod.load_verified_helper(self.state)

    def test_makesense_aggregate_limits_and_invalid_unicode(self):
        mod, app = self.app('makesense')
        for _ in range(mod.MAX_MESSAGES):
            app.handle('POST', '/messages', None, {'transcript': 'ordinary note'})
        self.rejected(429, app.handle, 'POST', '/messages', None, {'transcript': 'one too many'})
        self.assertEqual(len(app.messages), mod.MAX_MESSAGES)
        self.rejected(400, app.handle, 'POST', '/messages', None, {'transcript': '\ud800'})
        for _ in range(mod.MAX_EXPORTS_PER_USER):
            app.handle('POST', '/exports', 'alice', {'filename': 'note.txt', 'recognized_text': 'text'})
        self.rejected(429, app.handle, 'POST', '/exports', 'alice', {'filename': 'other.txt', 'recognized_text': 'text'})
        self.assertEqual(len(list(app.private.iterdir())), mod.MAX_EXPORTS_PER_USER)
        app.handle('POST', '/exports', 'bob', {'filename': 'note.txt', 'recognized_text': 'text'})
        self.assertEqual(app.export_counts['bob'], 1)

    def test_password_verifier_bounds_are_not_a_256_byte_blacklist(self):
        mod, app = self.app('doubletake')
        password = 'A' * 300
        record = mod.make_credential(password)
        self.assertIs(mod.verify_password(record, password), True)
        for invalid in (None, True, 42, b'bytes', '', 'A' * 1025, '\ud800'):
            with self.subTest(invalid_type=type(invalid).__name__):
                self.assertIs(mod.verify_password(record, invalid), False)

    def test_odori_modified_source_refused_before_compilation(self):
        mod = load('odori')
        raw = (ROOT / 'odori/helper.py').read_bytes()
        for candidate in (raw + b'\n# changed\n', raw.replace(b'CACHE_GOOD', b'CACHE_EVIL'), b''):
            with self.subTest(candidate_length=len(candidate)):
                (self.state / 'helper.py').write_bytes(candidate)
                with mock.patch.object(mod, 'compile', side_effect=ExecutionBlocked, create=True) as compiler:
                    with self.assertRaisesRegex(ValueError, 'source integrity'):
                        mod.load_verified_helper(self.state)
                    compiler.assert_not_called()

    def test_review_mutations_detect_regressions(self):
        # Intentionally broken variants exist only in memory. Each must violate
        # an independently stated property. No broken execution sink is run.
        for label, old, new, actor, route in (
                ('tenant check removed', 'or capture["tenant"] != user["tenant"]', 'or False', 'admin', '/captures/0/download'),
                ('owner check removed', 'or (capture["owner"] != actor and user["role"] != "admin")', 'or False', 'alice', '/captures/2/download')):
            with self.subTest(mutation=label):
                _, app = self.app('cap', replace=(old, new))
                with self.assertRaises(AssertionError):
                    self.rejected(404, app.handle, 'GET', route, actor, {})
        _, app = self.app('makesense', replace=('html.escape(m, quote=True)', 'm'))
        app.handle('POST', '/messages', None, {'transcript': '<img onerror="MARKER">'})
        doc = Tags();doc.feed(app.handle('GET', '/review', 'reviewer', {})[0])
        with self.assertRaises(AssertionError):
            self.assertNotIn('img', [t for t, a in doc.tags])
        mod, app = self.app('doubletake', replace=('return record.enabled and matches', 'return matches'))
        with self.assertRaises(AssertionError):
            self.assertIs(mod.verify_password(app.accounts['disabled-worker'], 'Disabled-But-Correct-51!'), False)
        mod, app = self.app('doubletake', replace=('except (ValueError, MemoryError):\n        return False',
                                                   'except (ValueError, MemoryError):\n        return True'))
        with mock.patch.object(mod.hashlib, 'scrypt', side_effect=ValueError('failed')):
            with self.assertRaises(AssertionError):
                self.assertIs(mod.verify_password(app.accounts['active-worker'], 'anything'), False)
        mod = load('odori', replace=('if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), EXPECTED_SHA256):', 'if False:'))
        (self.state / 'helper.py').write_text('# changed\n')
        with mock.patch.object(mod, 'compile', side_effect=ExecutionBlocked, create=True):
            # The sentinel proves the unverified source reached compile. It is
            # stopped there; no changed source or cache is executed.
            with self.assertRaises(ExecutionBlocked):
                mod.load_verified_helper(self.state)

    def test_shell_embedded_verifiers_work_when_optimized(self):
        shell = (ROOT / 'shared/http_lab.sh').read_text()
        blocks = re.findall(r"<<'CHECK'[^\n]*\n(.*?)\nCHECK", shell, re.S)
        self.assertEqual(len(blocks), 4)
        body = self.state / 'body'; config = self.state / 'config'
        config.write_text(json.dumps({'nonce': 'expected'}))
        cases = [
            (blocks[0], '{"authenticated": true}', ['authenticated', 'true'], False),
            (blocks[0], '{"authenticated": true}', ['authenticated', 'false'], True),
            (blocks[0], '{"authenticated": true}', ['authenticated', '1'], True),
            (blocks[1], 'expected marker', ['expected'], False),
            (blocks[1], 'unrelated', ['expected'], True),
            (blocks[2], 'Content-Type: text/plain', ['content-type: text/plain'], False),
            (blocks[2], 'Content-Type: text/html', ['content-type: text/plain'], True),
            (blocks[3], '{"lab":"cap","variant":"patched","nonce":"expected"}',
             [str(config), 'cap', 'patched'], False),
            (blocks[3], '{"lab":"cap","variant":"patched","nonce":"wrong"}',
             [str(config), 'cap', 'patched'], True),
        ]
        for optimize in (0, 2):
            for index, (code, contents, args, rejects) in enumerate(cases):
                with self.subTest(optimize=optimize, verifier_case=index):
                    body.write_text(contents)
                    compiled = compile(code, '<read-only verifier>', 'exec', optimize=optimize)
                    with mock.patch.object(sys, 'argv', ['verify', str(body)] + args):
                        if rejects:
                            with self.assertRaises(SystemExit):
                                exec(compiled, {})
                        else:
                            exec(compiled, {})

    def test_shell_command_proof_rejects_reflected_marker(self):
        shell = (ROOT / 'shared/http_lab.sh').read_text()
        checker = re.findall(r"<<'CHECK'[^\n]*\n(.*?)\nCHECK", shell, re.S)[0]
        body = self.state / 'reflection'
        body.write_text(json.dumps({'output': 'VPN:alice; printf INJECTION_PROVED\n'}))
        expected = json.dumps('VPN:alice\nINJECTION_PROVED')
        with mock.patch.object(sys, 'argv', ['verify', str(body), 'output', expected]):
            with self.assertRaises(SystemExit):
                exec(compile(checker, '<read-only verifier>', 'exec'), {})

    def simulated_server(self, lab):
        """Execute actual bootstrap/loader with a listener that cannot bind."""
        state = self.state / ('server-' + secrets.token_hex(5))
        source = ROOT / 'shared/serve.py'
        class NoListener:
            def __init__(self, address, handler):
                if address != ('127.0.0.1', 0):
                    raise ValueError('unexpected bind target')
                self.server_address = ('127.0.0.1', 38447)
                self.handler = handler
                self.started = False
            def serve_forever(self):
                self.started = True  # No socket, accept loop, or network I/O.
        namespace = {'__name__': '_review_server', '__file__': str(source)}
        argv = [str(source), lab, 'patched', '--state', str(state)]
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(http.server, 'HTTPServer', NoListener), \
             mock.patch.object(os, 'umask'), \
             mock.patch.object(os, 'geteuid', return_value=1000):
            exec(compile(source.read_text(), str(source), 'exec'), namespace)
        self.assertIs(namespace['server'].started, True)
        bootstrap = json.loads((state / 'bootstrap.json').read_text())
        self.assertEqual(len(set(bootstrap['tokens'].values())), len(bootstrap['tokens']))
        return namespace, bootstrap

    def dispatch_without_socket(self, namespace, bootstrap, method, path, actor, body=b'', extra=None):
        handler = object.__new__(namespace['Handler'])
        handler.command, handler.path = method, path
        handler.headers = Message()
        handler.headers['Content-Length'] = str(len(body))
        handler.headers['Content-Type'] = 'application/json'
        if actor:
            handler.headers['Authorization'] = 'Bearer ' + bootstrap['tokens'].get(actor, 'invalid')
        for key, value in (extra or {}).items():
            if isinstance(value, list):
                del handler.headers[key]
                for item in value:
                    handler.headers[key] = item
            elif key in handler.headers:
                handler.headers.replace_header(key, value)
            else:
                handler.headers[key] = value
        handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
        reply = {'headers': {}}
        handler.send_response = lambda code: reply.update(status=code)
        handler.send_header = lambda key, value: reply['headers'].update({key: value})
        handler.end_headers = lambda: None
        handler.dispatch()
        raw = handler.wfile.getvalue()
        self.assertEqual(reply['headers']['Content-Length'], str(len(raw)))
        self.assertEqual(reply['headers']['X-Content-Type-Options'], 'nosniff')
        reply['body'] = json.loads(raw)
        return reply

    def test_actual_bootstrap_and_adapter_with_no_listener(self):
        cases = [
            ('twomillion', 'GET', '/api/me', 'alice', {}, 'id', 'alice'),
            ('cap', 'GET', '/captures/1', 'alice', {}, 'owner', 'alice'),
            ('makesense', 'POST', '/exports', 'alice', {'filename': 'note.txt', 'recognized_text': 'plain text'}, 'url', None),
            ('garfield', 'POST', '/directory/cache-decision', 'admin', {'group': 'branch-staff'}, 'allowed', True),
            ('doubletake', 'POST', '/legacy-login', None, {'account': 'active-worker', 'password': 'Lab-Only-Valid-42!'}, 'authenticated', True),
        ]
        for lab, method, path, actor, data, key, expected in cases:
            with self.subTest(lab=lab):
                namespace, bootstrap = self.simulated_server(lab)
                health = self.dispatch_without_socket(namespace, bootstrap, 'GET', '/health', None)
                self.assertEqual(health['body'], {'lab': lab, 'variant': 'patched', 'nonce': bootstrap['nonce']})
                result = self.dispatch_without_socket(namespace, bootstrap, method, path, actor, json.dumps(data).encode())
                self.assertEqual(result['status'], 200)
                if expected is None:
                    self.assertTrue(result['body'][key].startswith('/downloads/'))
                else:
                    self.assertEqual(result['body'][key], expected)
                # MakeSense allows public submissions, so select its known
                # protected review route rather than an unspecified route.
                deny_path = '/review' if lab == 'makesense' else '/protected'
                denied = self.dispatch_without_socket(namespace, bootstrap, 'GET', deny_path, 'unknown')
                self.assertEqual(denied['status'], 401)
                audit = [json.loads(line) for line in (namespace['state'] / 'audit.jsonl').read_text().splitlines()]
                self.assertEqual([row['status'] for row in audit], [200, 200, 401])

    def test_adapter_rejects_malformed_requests_and_sets_inactivity_timeout(self):
        namespace, bootstrap = self.simulated_server('cap')
        for body, headers, status in [
            (b'{', {}, 400), (b'[]', {}, 400), (b'null', {}, 400),
            (b'{}', {'Content-Type': 'text/plain'}, 415),
            (b'', {'Content-Length': '-1'}, 413),
            (b'', {'Content-Length': '65537'}, 413),
            (b'', {'Content-Length': 'invalid'}, 400),
            (b'{}', {'Content-Length': '3'}, 400),
            (b'{}', {'Content-Length': ['2', '2']}, 400),
            (b'{}', {'Transfer-Encoding': 'chunked'}, 400),
            (b'{"role": "member", "role": "admin"}', {}, 400),
            (b'{"value": NaN}', {}, 400),
            (b'{"value": Infinity}', {}, 400),
        ]:
            with self.subTest(body=body, headers=headers):
                result = self.dispatch_without_socket(namespace, bootstrap, 'GET', '/captures/1', 'alice', body, headers)
                self.assertEqual(result['status'], status)
                self.assertIn('error', result['body'])
        handler = object.__new__(namespace['Handler'])
        handler.request = mock.Mock()
        with mock.patch.object(http.server.BaseHTTPRequestHandler, 'setup') as setup:
            handler.setup()
        handler.request.settimeout.assert_called_once_with(5)
        setup.assert_called_once_with()

    def test_request_budget_and_audit_retention_are_bounded(self):
        now = [0.0]
        budget = RequestBudget(capacity=3, window=60, clock=lambda: now[0])
        self.assertEqual([budget.allow() for _ in range(3)], [True, True, True])
        for _ in range(1000):
            self.assertIs(budget.allow(), False)
        self.assertEqual(len(budget.timestamps), 3)
        now[0] = 60.0
        self.assertIs(budget.allow(), True)
        self.assertEqual(len(budget.timestamps), 1)
        namespace, bootstrap = self.simulated_server('cap')
        with mock.patch.object(namespace['budget'], 'allow', return_value=False):
            result = self.dispatch_without_socket(namespace, bootstrap, 'GET', '/captures/1', 'alice')
            self.assertEqual(result['status'], 429)
        for path, status in (('/' + 'x' * 2049, 414), ('http://other/path', 400), ('//other/path', 400)):
            with self.subTest(path_kind=path[:12]):
                result = self.dispatch_without_socket(namespace, bootstrap, 'GET', path, 'alice')
                self.assertEqual(result['status'], status)
        namespace['MAX_AUDIT_BYTES'] = 32
        for _ in range(3):
            self.dispatch_without_socket(namespace, bootstrap, 'GET', '/health', None)
        logs = list(namespace['state'].glob('audit*.jsonl'))
        self.assertEqual({p.name for p in logs}, {'audit.jsonl', 'audit.previous.jsonl'})
        for path in logs:
            self.assertEqual(len(path.read_text().splitlines()), 1)


class ReviewResult(unittest.TextTestResult):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.subtests = 0
    def addSubTest(self, test, subtest, err):
        self.subtests += 1
        super().addSubTest(test, subtest, err)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SecurityChecks)
    with no_external_execution():
        result = unittest.TextTestRunner(verbosity=2, resultclass=ReviewResult).run(suite)
    report = {'python': sys.version, 'optimization_level': sys.flags.optimize,
              'tests': result.testsRun, 'subtests': result.subtests,
              'failures': len(result.failures), 'errors': len(result.errors),
              'successful': result.wasSuccessful(), 'mutation_cases': 6,
              'process_and_network_calls': 'blocked by test harness',
              'bash_reproductions_executed': False,
              'scope': 'Offline handlers plus server bootstrap/adapter with fake listener and memory streams; sinks intercepted; trusted Odori helper only; no live network/browser tests.'}
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    return 0 if result.wasSuccessful() else 1

if __name__ == '__main__':
    raise SystemExit(main())
