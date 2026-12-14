const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const pf = require('../src/preflight');

test('development layout is not checked for bundled files', () => assert.deepEqual(pf.checkInstall({ mode: 'development' }), []));

test('a damaged installation lists what is missing in plain words', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'cfi-'));
  const layout = { mode: 'installed', python: path.join(root, 'python.exe'), backendDir: root, staticDir: root, modelsDir: path.join(root, 'models'), ffmpeg: path.join(root, 'f.exe'), ffprobe: path.join(root, 'p.exe') };
  const probs = pf.checkInstall(layout);
  assert.ok(probs.some((p) => /Python engine/.test(p.what)) && probs.some((p) => /FFmpeg/.test(p.what)) && probs.some((p) => /AI model list/.test(p.what)));
  assert.match(probs[0].message, /run the Clip Factory installer again/);
});

test('unwritable data dir is a fatal problem', () => {
  const blocker = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'cfb-')), 'afile'); fs.writeFileSync(blocker, 'x');
  const p = pf.checkWritable(path.join(blocker, 'data'));  // a folder cannot be created inside a file
  assert.equal(p[0].fatal, true); assert.match(p[0].message, /cannot write/);
  assert.deepEqual(pf.checkWritable(fs.mkdtempSync(path.join(os.tmpdir(), 'cfw-'))), []);
});

test('system status becomes user-facing problems', () => {
  assert.equal(pf.checkSystem({ ffmpeg: { ffmpeg: false, ffprobe: true } })[0].code, 'ffmpeg');
  const sys = { ffmpeg: { ffmpeg: true, ffprobe: true }, ai: { models: { ok: false, problems: ['No Whisper model installed.'], integrity: { problems: ['file x is damaged'] } } } };
  const out = pf.checkSystem(sys);
  assert.equal(out.length, 2); assert.ok(out.every((o) => /reinstall/i.test(o.message)));
  assert.deepEqual(pf.checkSystem({ ffmpeg: { ffmpeg: true, ffprobe: true }, ai: { models: { ok: true, problems: [], integrity: { problems: [] } } } }), []);
});
