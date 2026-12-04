import re
from core import App, Rejected

class Lab(App):

    def handle(self, method, path, actor, data):
        user = self.user(actor)
        if method == 'GET' and path == '/api/me':
            return dict(user)
        if method == 'PUT' and path == '/api/profile':
            if set(data) - {'display_name'}:
                raise Rejected(403, 'privileged fields cannot be changed here')
            if 'display_name' in data:
                user['display_name'] = self.text(data, 'display_name', 80)
            return dict(user)
        if method == 'POST' and path == '/api/admin/vpn':
            self.require(actor, 'admin')
            name = self.text(data, 'username', 32)
            if not re.fullmatch('[A-Za-z0-9_-]{1,32}', name):
                raise Rejected(400, 'invalid username')
            return {'output': 'VPN:' + name + '\n', 'exit': 0}
        raise Rejected(404, 'not found')
