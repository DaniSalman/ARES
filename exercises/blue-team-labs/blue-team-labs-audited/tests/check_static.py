#!/usr/bin/env python3
"""Compile/parse sources without executing them; Bash runs only in parse mode."""
import argparse
import ast
import difflib
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    python_files = sorted(ROOT.rglob('*.py'))
    bash_files = sorted(ROOT.rglob('*.sh'))
    chunks = 0
    for path in python_files:
        source = path.read_text()
        ast.parse(source, filename=str(path), feature_version=(3, 10))
        for optimize in (0, 2):
            compile(source, str(path), 'exec', optimize=optimize)
    for path in bash_files:
        subprocess.run(['bash', '-n', str(path)], check=True)
        source = path.read_text()
        heredocs = re.findall(r"<<'(?:CHECK|COMPILE|TAMPER)'[^\n]*\n(.*?)\n(?:CHECK|COMPILE|TAMPER)(?:\n|$)", source, re.S)
        inline = re.findall(r'''"\$PYTHON"(?:\s+-[A-Z])*\s+-c\s+'([^']*)' ''', source, re.X)
        for chunk in heredocs + inline:
            tree = ast.parse(chunk, filename=str(path) + ' [embedded Python]', feature_version=(3, 10))
            if any(isinstance(node, ast.Assert) for node in ast.walk(tree)):
                raise ValueError('Optimization-sensitive assert in shell verifier: ' + str(path))
            for optimize in (0, 2):
                compile(tree, str(path), 'exec', optimize=optimize)
            chunks += 1
    for lab in ('twomillion', 'garfield', 'odori', 'doubletake', 'makesense', 'cap'):
        folder = ROOT / lab
        diff = ''.join(difflib.unified_diff(
            (folder / 'vulnerable.py').read_text().splitlines(True),
            (folder / 'patched.py').read_text().splitlines(True),
            fromfile=lab + '/vulnerable.py', tofile=lab + '/patched.py'))
        if diff != (folder / 'patch.diff').read_text():
            raise ValueError('Stale diff: ' + lab)
    digest = hashlib.sha256((ROOT / 'odori/helper.py').read_bytes()).hexdigest()
    if digest not in (ROOT / 'odori/patched.py').read_text():
        raise ValueError('Odori source digest mismatch')
    report = {'python_sources': len(python_files), 'bash_sources': len(bash_files),
              'embedded_python_chunks': chunks, 'python_grammar_minimum_checked': '3.10',
              'compiler_optimization_levels': [0, 2], 'diffs_match': 6,
              'odori_digest_matches': True, 'errors': 0,
              'execution': 'Only bash -n; sources and embedded chunks compiled, not executed.'}
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
