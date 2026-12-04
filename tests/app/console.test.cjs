const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const html = readFileSync(resolve(__dirname, '../../ui/index.html'), 'utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(match => match[1]);

function timers() {
  const pending = new Map();
  let id = 0;
  return {
    pending,
    setTimeout(callback) { pending.set(++id, callback); return id; },
    clearTimeout(key) { pending.delete(key); },
    fire() {
      const [key, callback] = pending.entries().next().value;
      pending.delete(key);
      callback();
    }
  };
}

function streams(overrides) {
  const context = vm.createContext(overrides);
  for (const script of scripts.slice(0, 2)) vm.runInContext(script, context);
  return context;
}

test('console scripts parse and require no external page assets', () => {
  assert.equal(scripts.length, 5);
  for (const script of scripts) new vm.Script(script);
  assert.doesNotMatch(html, /<(?:link|script|img)\b[^>]*(?:href|src)\s*=\s*["']https?:/i);
});

test('replay connection restores after disconnect and ignores obsolete sockets', () => {
  const clock = timers();
  const sockets = [];
  class Socket {
    constructor() { sockets.push(this); }
    close() {}
  }

  const context = streams({ ...clock, WebSocket: Socket });
  const Stream = vm.runInContext('WebSocketStream', context);
  const stream = new Stream('ws://localhost/ws');
  const received = [];
  stream.subscribe(event => received.push(event));
  stream.open();
  sockets[0].onclose();
  assert.match(received.at(-1).text, /Reconnecting/);
  assert.equal(clock.pending.size, 1);
  clock.fire();

  sockets[0].onmessage({ data: '{"type":"old-socket"}' });
  sockets[0].onclose();
  assert.equal(received.length, 1);
  assert.equal(clock.pending.size, 0);
  sockets[1].onopen();
  sockets[1].onmessage({ data: '{"type":"run_state","state":"paused"}' });
  assert.equal(received.at(-1).state, 'paused');

  stream.stop();
  sockets[1].onclose();
  assert.equal(clock.pending.size, 0);
});

test('mock replay reports the correct timestamps across pause and resume', () => {
  const clock = timers();
  const context = streams(clock);
  const source = vm.runInContext('new MockStream(SCENARIO)', context);
  const received = [];
  source.subscribe(event => received.push(event));
  source.start();
  clock.fire();
  assert.equal(received.at(-1).t, 120);
  source.pause();
  assert.equal(received.at(-1).state, 'paused');
  source.start();
  assert.equal(received.at(-1).state, 'running');
  clock.fire();
  assert.equal(received.at(-1).t, 300);
  source.replay();
  assert.equal(received.at(-1).state, 'idle');
});

test('chat waits for source selection and preserves the next draft while sending', async () => {
  const nodes = new Map();
  function element() {
    return {
      children: [],
      dataset: {},
      handlers: {},
      value: '',
      appendChild(child) { this.children.push(child); },
      setAttribute() {},
      addEventListener(name, handler) { this.handlers[name] = handler; }
    };
  }
  for (const id of ['chatInput', 'chatForm', 'chatSend', 'chatShortcuts', 'chatLog', 'chatBody', 'connBadge']) {
    nodes.set(id, element());
  }
  const shortcut = element();
  shortcut.dataset.chat = 'source brief';
  nodes.get('chatShortcuts').querySelectorAll = () => [shortcut];
  const document = {
    readyState: 'complete',
    getElementById: id => nodes.get(id),
    createElement: element
  };
  const window = {};
  const posts = [];
  let respond;
  const context = vm.createContext({
    ...timers(), document, window, AbortController,
    fetch: (_url, request) => {
      posts.push(JSON.parse(request.body));
      return new Promise(resolve => { respond = resolve; });
    }
  });
  vm.runInContext(scripts.find(script => script.includes('async function send(raw)')), context);
  const form = nodes.get('chatForm');
  const input = nodes.get('chatInput');
  const submit = () => form.handlers.submit({ preventDefault() {} });

  input.value = 'review status';
  submit();
  assert.equal(posts.length, 0);
  assert.equal(input.value, 'review status');

  window.ARES_BACKEND = true;
  window.ARES_onSourceReady(true);
  submit();
  assert.deepEqual(posts, [{ message: 'review status' }]);
  assert.equal(nodes.get('chatSend').disabled, true);

  input.value = 'source brief';
  submit();
  assert.equal(posts.length, 1);
  assert.equal(input.value, 'source brief');
  respond({ ok: true, json: async () => ({ reply: 'No reports submitted.' }) });
  await new Promise(setImmediate);
  assert.equal(nodes.get('chatSend').disabled, false);
  assert.equal(nodes.get('chatLog').children.at(-1).children.at(-1).textContent, 'No reports submitted.');
});
