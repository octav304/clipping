// A stand-in for the Python backend: same contract (health, token, graceful shutdown), driven by FAKE_MODE.
const http = require('node:http');
const mode = process.env.FAKE_MODE || 'ok';
const port = Number(process.env.CLIPFACTORY_PORT);
const token = process.env.CLIPFACTORY_API_TOKEN;
if (mode === 'crash-now') { console.error('boom: import failed'); process.exit(3); }
const delay = mode === 'slow' ? 1200 : 0;
setTimeout(() => {
  const srv = http.createServer((req, res) => {
    if (req.url === '/api/health') { res.end('{"ok":true}'); return; }
    if (req.headers['x-clipfactory-token'] !== token) { res.statusCode = 401; res.end('{}'); return; }
    if (req.url === '/api/system/shutdown' && req.method === 'POST') {
      if (mode === 'ignore-shutdown') { res.end('{"ok":true}'); return; }
      res.end('{"ok":true}'); setTimeout(() => process.exit(0), 50); return;
    }
    if (req.url === '/api/crash-me') { res.end('{}'); process.exit(9); }
    res.setHeader('content-type', 'application/json'); res.end(JSON.stringify({ path: req.url, env: { offline: process.env.CLIPFACTORY_OFFLINE, provider: process.env.CLIPFACTORY_LLM_PROVIDER, anthropic: process.env.ANTHROPIC_API_KEY || null } }));
  });
  srv.listen(port, '127.0.0.1', () => console.log('fake backend listening'));
}, delay);
setInterval(() => {}, 1000);
