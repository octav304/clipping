const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { EventEmitter } = require('node:events');
const { compareVersions, evaluate, validateFeed, download, getJson, checkForUpdate } = require('../src/updater');

const good = (o = {}) => ({ version: '1.2.0', url: 'https://example.com/ClipFactory-Update-1.2.0.exe', sha256: 'a'.repeat(64), size: 10, ...o });

test('version ordering', () => {
  assert.equal(compareVersions('1.2.0', '1.1.9'), 1);
  assert.equal(compareVersions('1.10.0', '1.9.0'), 1);
  assert.equal(compareVersions('1.1.0', '1.1.0'), 0);
  assert.equal(compareVersions('v1.0.0', '1.0.1'), -1);
  assert.equal(compareVersions('1.2.0-beta.1', '1.2.0'), -1);
  assert.throws(() => compareVersions('latest', '1.0.0'));
});

test('feed validation rejects insecure or incomplete feeds', () => {
  assert.deepEqual(validateFeed(good()), []);
  assert.ok(validateFeed(good({ url: 'http://x/y.exe' })).length);
  assert.ok(validateFeed(good({ sha256: 'zz' })).length);
  assert.ok(validateFeed(good({ size: 0 })).length);
  assert.ok(validateFeed(null).length);
});

test('evaluate: up to date, available, full install needed, invalid', () => {
  assert.equal(evaluate('1.2.0', good()).status, 'up-to-date');
  assert.equal(evaluate('1.1.0', good()).status, 'available');
  assert.equal(evaluate('1.1.0', good({ requiresFullInstall: true })).status, 'needs-full-install');
  assert.equal(evaluate('1.0.0', good({ minimumVersion: '1.1.0' })).status, 'needs-full-install');
  assert.equal(evaluate('1.1.0', { version: '2.0.0' }).status, 'invalid');
});

test('no feed configured means disabled, no network', async () => {
  assert.deepEqual(await checkForUpdate('', '1.1.0'), { status: 'disabled' });
  await assert.rejects(() => getJson('http://insecure/x'), /https/);
});

function fakeGet(body, status = 200) {
  return (url, opts, cb) => {
    const req = new EventEmitter();
    const res = new EventEmitter();
    res.statusCode = status; res.headers = {}; res.setEncoding = () => {}; res.resume = () => {}; res.pipe = (out) => { out.end(body); return out; };
    setImmediate(() => { cb(res); if (!res.pipe.called) setImmediate(() => { res.emit('data', body); res.emit('end'); }); });
    req.destroy = () => {};
    return req;
  };
}

test('download verifies size and checksum before keeping the file', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cfu-'));
  const body = Buffer.from('installer-bytes');
  const feed = good({ size: body.length, sha256: crypto.createHash('sha256').update(body).digest('hex') });
  const f = await download(feed, dir, { get: fakeGet(body) });
  assert.ok(fs.existsSync(f)); assert.equal(fs.readFileSync(f).toString(), 'installer-bytes');
});

test('a tampered download is rejected and removed', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cfu-'));
  const body = Buffer.from('installer-bytes');
  const feed = good({ size: body.length, sha256: 'b'.repeat(64) });
  await assert.rejects(() => download(feed, dir, { get: fakeGet(body) }), /checksum/);
  assert.deepEqual(fs.readdirSync(dir), []);
});

test('a truncated download is rejected', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cfu-'));
  const body = Buffer.from('short');
  await assert.rejects(() => download(good({ size: 999, sha256: crypto.createHash('sha256').update(body).digest('hex') }), dir, { get: fakeGet(body) }), /expected 999/);
});
