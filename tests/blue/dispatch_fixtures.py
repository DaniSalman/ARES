"""Synthetic applications that dispatch requests by branching on the path or method in code, shared
by the v2.1 tests (the dispatch extractor, the sink inventory, ``graph_query``). Written for these
tests; each is a few dozen lines and none is taken from an evaluation case."""

from __future__ import annotations

PY_SERVER = '''import subprocess
import sqlite3
from http.server import BaseHTTPRequestHandler


def run_job(cmd):
    return subprocess.run(cmd, shell=True)


def save_note(owner, text):
    db = sqlite3.connect("x.db")
    db.execute("insert into notes values (?, ?)", (owner, text))


def require_admin(user):
    if user != "root":
        raise PermissionError()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
        elif self.path.startswith("/files/"):
            data = open("/srv" + self.path).read()
            self.wfile.write(data.encode())
        elif self.path in ("/a", "/b"):
            save_note("x", "y")

    def do_POST(self):
        user = self.authenticate()
        if self.path == "/run":
            run_job(self.rfile.read())
        elif self.path == "/notes":
            require_admin(user)
            save_note(user, "t")
        else:
            self.send_response(404)
'''

JS_SERVER = '''const http = require('http');
const { exec } = require('child_process');
const fs = require('fs');

function runReport(name) {
  return exec('report ' + name);
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  if (req.method === 'GET' && url.pathname === '/status') {
    res.end('ok');
  } else if (req.method === 'POST' && url.pathname === '/report') {
    runReport(url.searchParams.get('name'));
    res.end('done');
  } else if (url.pathname.startsWith('/static/')) {
    fs.readFile('.' + url.pathname, (e, d) => res.end(d));
  }
});

function handleSwitch(req, res) {
  switch (req.url) {
    case '/one':
      runReport('1');
      break;
    case '/two':
    case '/three':
      fs.unlinkSync('x');
      break;
    default:
      res.end();
  }
}

const routes = {
  '/legacy': legacyHandler,
  '/old': oldHandler,
};
function legacyHandler(req, res) { exec('legacy'); }
function oldHandler(req, res) { res.end('old'); }
server.listen(8000);
'''

CS_SERVER = '''using System.Net;

public class Server
{
    public void Handle(HttpListenerContext ctx)
    {
        var path = ctx.Request.Url.AbsolutePath;
        if (path == "/ping" && ctx.Request.HttpMethod == "GET")
        {
            Respond(ctx, "pong");
        }
        else if (path.StartsWith("/admin") && ctx.Request.HttpMethod == "POST")
        {
            Purge(path);
        }
        switch (path)
        {
            case "/x":
                Respond(ctx, "x");
                break;
            case "/y":
                Purge("y");
                break;
        }
    }

    void Respond(HttpListenerContext c, string s)
    {
        c.Response.Close();
    }

    void Purge(string s)
    {
        System.IO.File.Delete(s);
    }
}
'''

JAVA_SERVER = '''import com.sun.net.httpserver.HttpExchange;

public class Dispatcher {
    public void handle(HttpExchange ex) throws java.io.IOException {
        String path = ex.getRequestURI().getPath();
        String method = ex.getRequestMethod();
        if ("/items".equals(path) && "GET".equals(method)) {
            listItems(ex);
        } else if (path.startsWith("/items/") && method.equals("DELETE")) {
            removeItem(ex);
        }
    }

    void listItems(HttpExchange ex) {
        ex.close();
    }

    void removeItem(HttpExchange ex) {
        Runtime.getRuntime().exec("rm x");
    }
}
'''

PHP_SERVER = '''<?php
function route() {
    $uri = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
    $method = $_SERVER['REQUEST_METHOD'];
    if ($uri === '/login' && $method === 'POST') {
        do_login();
    } elseif ($uri === '/admin/purge') {
        purge_all();
    }
    $parts = explode('/', trim($uri, '/'));
    if ($parts[0] == 'users') {
        show_user($parts);
    }
}
function do_login() { return 1; }
function purge_all() { return shell_exec('purge'); }
function show_user($p) { return $p; }
'''
