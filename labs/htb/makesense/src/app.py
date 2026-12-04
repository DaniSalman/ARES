from core import App, Rejected

class Lab(App):

    def __init__(self, state):
        super().__init__(state)
        self.messages = []
        self.saved = {}

    def handle(self, method, path, actor, data):
        if method == 'POST' and path == '/messages':
            self.messages.append(self.text(data, 'transcript'))
            return {'id': len(self.messages) - 1}
        if method == 'GET' and path == '/review':
            self.require(actor, 'reviewer')
            return ('<!doctype html><title>Review</title>' + ''.join(('<article>' + m + '</article>' for m in self.messages)), 'text/html', {})
        if method == 'POST' and path == '/exports':
            self.user(actor)
            name = self.text(data, 'filename', 80)
            if '/' in name or '\\' in name or name in ('', '.', '..'):
                raise Rejected(400, 'invalid filename')
            directory = self.state / 'export-data' / actor
            directory.mkdir(parents=True, exist_ok=True)
            file = directory / name
            file.write_text(self.text(data, 'recognized_text'))
            self.saved[actor, name] = {'path': file, 'owner': actor}
            return {'url': '/saved/' + name}
        if method == 'GET' and path.startswith('/saved/'):
            self.user(actor)
            item = self.saved.get((actor, path.removeprefix('/saved/')))
            if item is None or item['owner'] != actor:
                raise Rejected(404, 'not found')
            file = item['path']
            if file.suffix == '.py':
                return {'output': self.run_python(file)}
            return (file.read_text(), 'text/plain', {})
        raise Rejected(404, 'not found')
