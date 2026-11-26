import hashlib
from core import App, Rejected

def legacy_hash(password):
    if len(password.encode()) > 256:
        return '*'
    return hashlib.sha256(password.encode()).hexdigest()

class Lab(App):

    def __init__(self, state):
        super().__init__(state)
        self.overlay = self.state / 'container-files'
        self.overlay.mkdir()
        self.helper = self.overlay / 'decompress.py'
        self.helper.write_text("import base64, lzma, sys\nblob = base64.b64decode(sys.stdin.read(), validate=True)\ndecoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=16777216)\ndata = decoder.decompress(blob, max_length=65537)\nif len(data) > 65536 or not decoder.eof or decoder.unused_data:\n    raise ValueError('invalid compressed data')\nsys.stdout.write(data.decode('utf-8'))\n")

    def handle(self, method, path, actor, data):
        if method == 'POST' and path == '/legacy-login':
            account = self.text(data, 'account', 40)
            stored = {'disabled-worker': '*', 'active-worker': legacy_hash('Lab-Only-Valid-42!')}.get(account)
            candidate = legacy_hash(self.text(data, 'password', 1024))
            return {'authenticated': stored is not None and candidate == stored}
        self.user(actor)
        if method == 'PUT' and path == '/deploy/helper':
            self.helper.write_text(self.text(data, 'source'))
            return {'written': True}
        if method == 'POST' and path == '/deploy/archive':
            return {'output': self.run_python(self.helper, self.text(data, 'archive_b64', 32768))}
        raise Rejected(404, 'not found')
