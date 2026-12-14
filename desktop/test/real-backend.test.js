// Runs the REAL Python backend exactly as the desktop app launches it (same environment, token, offline mode) — skipped when no dev venv exists.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { BackendManager, request } = require('../src/backend');
const { resolveLayout, backendEnv } = require('../src/layout');

const repoRoot = path.resolve(__dirname, '..', '..');
const layout = resolveLayout({ isPackaged: false, execPath: '', repoRoot });
const have = fs.existsSync(layout.python) && fs.existsSync(path.join(repoRoot, 'backend', 'app', 'main.py'));

test('real backend: token gate, offline AI status, graceful shutdown, data persists', { skip: !have && 'no dev venv', timeout: 120000 }, async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'cf-real-'));
  const mk = () => new BackendManager({
    command: layout.python, args: ['-m', 'app.main'], cwd: layout.backendDir, token: 'real-token-xyz', logFile: path.join(data, 'logs', 'desktop.log'),
    env: backendEnv({ layout: { ...layout, modelsDir: path.join(data, 'no-models') }, dataDir: data, port: 0, token: 'real-token-xyz', base: { ...process.env, ANTHROPIC_API_KEY: 'sk-ant-should-be-ignored' } }),
    startTimeoutMs: 90000,
  });
  let b = mk();
  const port = await b.start();
  try {
    assert.equal((await request(port, '/api/campaigns')).status, 401, 'no token must be refused');
    assert.equal((await request(port, '/')).status, 401, 'UI files need the token too');
    const sys = await b.api('/api/system');
    assert.equal(sys.status, 200);
    assert.equal(sys.json.ai.models.offline, true);
    assert.equal(sys.json.llm.anthropic.available, false, 'cloud key from the user environment must be ignored');
    assert.equal(sys.json.ai.models.ok, false);                       // no models in this temp folder -> reported, not hidden
    assert.ok(sys.json.ai.models.problems.length > 0);
    const created = await new Promise((resolve, reject) => {
      const req = require('node:http').request({ host: '127.0.0.1', port, path: '/api/campaigns', method: 'POST', headers: { 'X-ClipFactory-Token': 'real-token-xyz', 'content-type': 'application/json' } }, (res) => { let d = ''; res.on('data', (c) => (d += c)); res.on('end', () => resolve(JSON.parse(d))); });
      req.on('error', reject); req.end(JSON.stringify({ name: 'persist me' }));
    });
    assert.ok(created.id);
    const r = await b.stop();
    assert.equal(r.graceful, true, 'backend must exit by itself after /api/system/shutdown');
    // second launch on the same data folder sees the campaign
    b = mk();
    await b.start();
    const list = await b.api('/api/campaigns');
    assert.deepEqual(list.json.map((c) => c.name), ['persist me']);
    assert.ok(fs.readFileSync(path.join(data, 'logs', 'clipfactory.log'), 'utf8').length > 0, 'backend wrote its own log file');
  } finally { await b.stop(); }
});
