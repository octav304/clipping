const test = require('node:test');
const assert = require('node:assert');
const { resolveLayout, backendEnv } = require('../src/layout');

test('installed layout points at the folders next to the exe', () => {
  const l = resolveLayout({ isPackaged: true, execPath: 'C:\\Program Files\\Clip Factory\\ClipFactory.exe', repoRoot: '/x', platform: 'win32' });
  assert.equal(l.mode, 'installed');
  assert.match(l.python.replace(/\\/g, '/'), /python\/python\.exe$/);
  for (const k of ['backendDir', 'staticDir', 'modelsDir', 'ffmpeg', 'ffprobe']) assert.ok(l[k]);
});

test('backend env is offline, local-AI and ignores cloud keys from the user machine', () => {
  const l = resolveLayout({ isPackaged: true, execPath: '/opt/cf/ClipFactory', repoRoot: '/x', platform: 'linux' });
  const env = backendEnv({ layout: l, dataDir: '/d', port: 1234, token: 't', base: { PATH: '/usr/bin', ANTHROPIC_API_KEY: 'sk-ant-x', OPENAI_API_KEY: 'sk-o', CLIPFACTORY_LLM_PROVIDER: 'anthropic', CLIPFACTORY_OFFLINE: '0', HOME: '/h' } });
  assert.equal(env.ANTHROPIC_API_KEY, undefined);
  assert.equal(env.OPENAI_API_KEY, undefined);
  assert.equal(env.CLIPFACTORY_LLM_PROVIDER, 'local');
  assert.equal(env.CLIPFACTORY_OFFLINE, '1');
  assert.equal(env.CLIPFACTORY_API_TOKEN, 't');
  assert.equal(env.CLIPFACTORY_PORT, '1234');
  assert.equal(env.PYTHONNOUSERSITE, '1');
  assert.equal(env.HOME, '/h');
  assert.ok(env.PATH.startsWith('/opt/cf/ffmpeg'));
});
