const test = require('node:test');
const assert = require('node:assert');
const { JobNotifier } = require('../src/notifier');

const J = (id, type, status, error) => ({ id, type, status, error });

test('first look never notifies (jobs finished before the app opened are not news)', () => {
  const n = new JobNotifier();
  assert.deepEqual(n.update([J(1, 'export', 'done'), J(2, 'analyze', 'failed')]), []);
});

test('notifies once when a running job completes or fails', () => {
  const n = new JobNotifier();
  n.update([J(1, 'analyze', 'running')]);
  const a = n.update([J(1, 'analyze', 'done')]);
  assert.equal(a.length, 1); assert.match(a[0].title, /Moment detection finished/);
  assert.deepEqual(n.update([J(1, 'analyze', 'done')]), []);
  n.update([J(2, 'transcribe', 'running')]);
  const f = n.update([J(2, 'transcribe', 'failed', 'Out of memory')]);
  assert.equal(f[0].level, 'error'); assert.match(f[0].body, /Out of memory/);
});

test('many renders collapse into one notification', () => {
  const n = new JobNotifier();
  n.update([1, 2, 3, 4, 5].map((i) => J(i, 'render_clip', 'running')));
  const out = n.update([1, 2, 3, 4, 5].map((i) => J(i, 'render_clip', 'done')));
  assert.equal(out.length, 1); assert.match(out[0].title, /5 clips ready/);
});

test('imports alone stay quiet', () => {
  const n = new JobNotifier();
  n.update([J(1, 'ingest', 'running')]);
  assert.deepEqual(n.update([J(1, 'ingest', 'done')]), []);
});
