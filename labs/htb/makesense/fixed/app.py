import html
import secrets
from core import App, Rejected
MAX_MESSAGES = 128
MAX_EXPORTS_PER_USER = 32

class Lab(App):

    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}
        self.export_counts = {}
        self.private = self.state / 'private-exports'
        self.private.mkdir(mode=448)

    def handle(self, method, path, actor, data):
        if method == 'POST' and path == '/messages':
            text = self.text(data, 'transcript')
            if len(self.messages) >= MAX_MESSAGES:
                raise Rejected(429, 'submission storage limit reached')
            self.messages.append(text)
            return {'id': len(self.messages) - 1}
        if method == 'GET' and path == '/review':
            self.require(actor, 'reviewer')
            return ('<!doctype html><title>Review</title>' + ''.join(('<article>' + html.escape(m, quote=True) + '</article>' for m in self.messages)), 'text/html', {'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
        if method == 'POST' and path == '/exports':
            self.user(actor)
            self.text(data, 'filename', 80)
            text = self.text(data, 'recognized_text')
            if self.export_counts.get(actor, 0) >= MAX_EXPORTS_PER_USER:
                raise Rejected(429, 'export storage limit reached')
            ident = secrets.token_hex(16)
            file = self.private / (ident + '.txt')
            with file.open('x', encoding='utf-8') as stream:
                stream.write(text)
            self.saved[ident] = {'path': file, 'owner': actor}
            self.export_counts[actor] = self.export_counts.get(actor, 0) + 1
            return {'url': '/downloads/' + ident}
        if method == 'GET' and path.startswith('/downloads/'):
            self.user(actor)
            item = self.saved.get(path.removeprefix('/downloads/'))
            if item is None or item['owner'] != actor:
                raise Rejected(404, 'not found')
            return (item['path'].read_text(encoding='utf-8'), 'text/plain', {'Content-Disposition': 'attachment; filename="transcript.txt"', 'Content-Security-Policy': "sandbox; default-src 'none'"})
        raise Rejected(404, 'not found')
