const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { BackendManager } = require('../src/backend');

const FAKE = path.join(__dirname, 'fixtures', 'fake-backend.js');
const mk = (mode, extra = {}) => new BackendManager({
  command: process.execPath, args: [FAKE], cwd: __dirname, token: 'tok-123',
  env: { ...process.env, FAKE_MODE: mode, CLIPFACTORY_API_TOKEN: 'tok-123', ANTHROPIC_API_KEY: '' },
  restartDelayMs: 50, startTimeoutMs: 8000, graceMs: 800, ...extra,
});

test('starts, answers health, and stops gracefully', async () => {
  const b = mk('ok');
  const port = await b.start();
  assert.ok(port > 0);
  assert.equal(b.state, 'ready');
  const r = await b.api('/api/anything');
  assert.equal(r.status, 200);
  const res = await b.stop();
  assert.equal(res.graceful, true);
  assert.equal(b.state, 'stopped');
});

test('uses a different free port every launch and rejects calls without the token', async () => {
  const a = mk('ok'), c = mk('ok');
  const [p1, p2] = [await a.start(), await c.start()];
  assert.notEqual(p1, p2);
  const { request } = require('../src/backend');
  assert.equal((await request(p1, '/api/x')).status, 401);
  await a.stop(); await c.stop();
});

test('a slow start is waited for, with progress events', async () => {
  const b = mk('slow');
  let progress = 0;
  b.on('progress', () => progress++);
  await b.start();
  assert.ok(progress > 0);
  await b.stop();
});

test('a backend that dies while starting gives a readable error with its output', async () => {
  const b = mk('crash-now');
  await assert.rejects(() => b.start(), (e) => { assert.match(e.message, /exited while starting/); assert.match(e.message, /boom: import failed/); return true; });
  assert.equal(b.state, 'failed');
});

test('a backend that never answers times out', async () => {
  const b = mk('ok', { args: ['-e', 'setInterval(()=>{},1000)'], startTimeoutMs: 700 });
  await assert.rejects(() => b.start(), /did not answer within/);
  assert.equal(b.child, null);
});

test('forced kill when the backend ignores the shutdown request', async () => {
  const b = mk('ignore-shutdown');
  await b.start();
  const res = await b.stop();
  assert.equal(res.graceful, false);
  assert.equal(b.child, null);
});

test('restarts after a crash and reports recovery', async () => {
  const b = mk('ok');
  await b.start();
  const first = b.port;
  const recovered = new Promise((r) => b.once('recovered', r));
  const restarting = new Promise((r) => b.once('restarting', r));
  await b.api('/api/crash-me').catch(() => {});
  await restarting; await recovered;
  assert.equal(b.state, 'ready');
  assert.equal((await b.api('/api/x')).status, 200);
  assert.ok(typeof first === 'number');
  await b.stop();
});

test('gives up after repeated crashes and says so', async () => {
  const b = mk('ok', { maxRestarts: 2 });
  await b.start();
  const fatal = new Promise((r) => b.once('fatal', r));
  // crash it every time it comes back
  b.on('recovered', () => b.api('/api/crash-me').catch(() => {}));
  await b.api('/api/crash-me').catch(() => {});
  const err = await fatal;
  assert.match(err.message, /stopped \d+ times/);
  assert.equal(b.state, 'failed');
  await b.stop();
});

test('writes the backend output to the log file', async () => {
  const logFile = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'cf-')), 'logs', 'desktop.log');
  const b = mk('ok', { logFile });
  await b.start(); await b.stop();
  await new Promise((r) => setTimeout(r, 100));
  assert.match(fs.readFileSync(logFile, 'utf8'), /fake backend listening/);
});
