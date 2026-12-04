import argparse
import hashlib
import hmac
import os
import stat
from pathlib import Path
EXPECTED_SHA256 = '6b1adcade0ad8113145ec6c292f5d7cb0490cea7d1c13459b195a259a29224f3'
MAX_SOURCE_BYTES = 65536

def check_metadata(info, *, directory=False):
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_type or info.st_mode & 18 or info.st_uid not in {0, os.geteuid()}:
        raise ValueError('unsafe deployment ownership, permissions, or file type')

def read_source_file(deployment):
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        directory = os.open(Path(deployment).absolute(), flags | os.O_DIRECTORY)
        try:
            check_metadata(os.fstat(directory), directory=True)
            try:
                cache = os.stat('__pycache__', dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                check_metadata(cache, directory=True)
            source = os.open('helper.py', flags | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(source, 'rb') as stream:
                info = os.fstat(stream.fileno())
                check_metadata(info)
                if info.st_size > MAX_SOURCE_BYTES:
                    raise ValueError('helper source too large')
                raw = stream.read(MAX_SOURCE_BYTES + 1)
                if len(raw) > MAX_SOURCE_BYTES:
                    raise ValueError('helper source grew beyond limit')
                return raw
        finally:
            os.close(directory)
    except OSError as exc:
        raise ValueError('cannot safely open helper deployment') from exc

def load_verified_helper(deployment):
    raw = read_source_file(deployment)
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), EXPECTED_SHA256):
        raise ValueError('source integrity verification failed')
    source = str(Path(deployment).absolute() / 'helper.py')
    namespace = {'__name__': 'archive_helper', '__file__': source}
    exec(compile(raw, source, 'exec'), namespace)
    return namespace

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('deployment')
    args = parser.parse_args()
    try:
        module = load_verified_helper(args.deployment)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(module['archive_label']())
if __name__ == '__main__':
    main()
