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
  assert.equal(scripts.length, 7);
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
  sockets[0].onopen();
  sockets[0].onclose();
  assert.match(received.at(-1).text, /Reconnecting/);
  assert.equal(clock.pending.size, 1);
  clock.fire();

  sockets[0].onmessage({ data: '{"type":"old-socket"}' });
  sockets[0].onclose();
  assert.equal(received.length, 1);
  assert.equal(clock.pending.size, 0);
  sockets[1].onopen();
  assert.equal(received.at(-1).type, 'stream_reset');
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

test('overview follows real handoffs, preserves claim strength, and clears on replay', () => {
  const nodes = new Map();
  function element() {
    const children = [];
    const handlers = {};
    const classes = new Set();
    return {
      dataset: {}, children, handlers, hidden: false, textContent: '',
      classList: { add: name => classes.add(name), remove: name => classes.delete(name) },
      addEventListener: (name, handler) => { handlers[name] = handler; },
      setAttribute() {}, focus() {},
      append(...items) { children.push(...items); },
      replaceChildren(...items) { children.splice(0, children.length, ...items); },
      get childElementCount() { return children.length; },
      querySelector(selector) {
        if (!this.parts) this.parts = new Map();
        if (!this.parts.has(selector)) this.parts.set(selector, element());
        return this.parts.get(selector);
      }
    };
  }
  const ids = ['ovMode', 'ovConnection', 'ovRunState', 'ovSubtitle', 'ovRedName',
    'ovEdgeRed', 'ovEdgeBlue', 'ovEdgeCross', 'ovFinding', 'ovCandidate', 'ovHistory',
    'ovInspector', 'ovShell', 'ovClose', 'ovInspectorBody', 'ovInspectorTitle',
    'ovRun', 'ovPause', 'ovDetails', 'ovReturn', 'ovFullFlow', 'app'];
  ids.forEach(id => nodes.set(id, element()));
  nodes.get('ovInspector').hidden = true;
  const agents = Object.fromEntries(['red', 'orchestrator', 'blue'].map(name => {
    const node = element(); node.dataset.agent = name; return [name, node];
  }));
  const tabs = ['overview', 'history', 'code', 'evidence'].map(name => {
    const tab = element(); tab.dataset.tab = name; return tab;
  });
  const callbacks = {};
  const document = {
    readyState: 'loading',
    getElementById: id => nodes.get(id),
    querySelector: selector => agents[selector.match(/data-agent="([^"]+)"/)?.[1]],
    querySelectorAll: selector => selector === '.ov-node' ? Object.values(agents) :
      selector === '.ov-tabs button' ? tabs : [],
    createElement: element,
    createTextNode: value => ({ textContent: value }),
    addEventListener: (name, callback) => { callbacks[name] = callback; }
  };
  const context = streams({ document, window: {}, Date, console });
  vm.runInContext(scripts.at(-1), context);
  callbacks.DOMContentLoaded();
  const bus = vm.runInContext('ARES.bus', context);
  const emit = event => bus.emit(event);
  vm.runInContext(`ARES.setRedDetailAdapter({
    supports: run => run.red_backend === 'artex',
    renderDetails: (_model, mount) => {
      const item = document.createElement('p'); item.textContent = 'ARTEX detail'; mount.append(item);
    }
  })`, context);
  emit({ type: 'run_state', state: 'running', mode: 'live', red_backend: 'cai', t: 0 });
  emit({ type: 'agent_status', agent: 'red', status: 'thinking', activity: 'Assessing the target', t: 1200 });
  emit({ type: 'handoff', from: 'orchestrator', to: 'red', reason: 'discovery', t: 1000 });
  emit({ type: 'finding', id: 'F1', title: 'Access review', verdict: 'confirmed', t: 1400 });
  emit({ type: 'candidate', id: 'cand-1', finding_id: 'F1', stage: 'generated', t: 1500 });
  assert.equal(nodes.get('ovMode').textContent, 'live');
  assert.equal(nodes.get('ovRedName').textContent, 'Red · CAI');
  assert.equal(agents.red.querySelector('.ov-node-activity').textContent, 'Assessing the target');
  assert.equal(nodes.get('ovEdgeRed').querySelector('.ov-arrow').textContent, '←');
  assert.match(nodes.get('ovFinding').querySelector('.ov-card-sub').textContent, /needs_validation/);
  assert.equal(nodes.get('ovCandidate').querySelector('.ov-card-main').textContent, 'cand-1');
  agents.red.handlers.click();
  assert.equal(nodes.get('ovInspector').hidden, false);
  emit({ type: 'stream_reset', t: 0 });
  assert.equal(nodes.get('ovCandidate').querySelector('.ov-card-main').textContent, 'No candidate yet');
  assert.equal(nodes.get('ovInspector').hidden, false);
  emit({ type: 'agent_status', agent: 'red', status: 'done', activity: 'Assessment complete', t: 2000 });
  assert.match(nodes.get('ovInspectorBody').children[0].textContent, /done/);
  emit({ type: 'run_state', state: 'running', mode: 'live', red_backend: 'artex', t: 2100 });
  assert.equal(nodes.get('ovInspectorBody').children.at(-1).textContent, 'ARTEX detail');
  emit({ type: 'run_state', state: 'idle', mode: 'simulated', t: 0 });
  emit({ type: 'step', agent: 'blue', index: 7, action: 'Build fix', observation: 'DIFF:+safe line', t: 4000 });
  assert.equal(nodes.get('ovCandidate').querySelector('.ov-card-main').textContent, 'Replay diff');
  nodes.get('ovCandidate').handlers.click();
  assert.equal(nodes.get('ovInspectorBody').children.at(-1).textContent, '+safe line');
});
