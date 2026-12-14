'use strict';
/* Owns the Python backend process: start, wait until it really answers, restart if it dies, stop gracefully. No Electron imports (unit-testable). */
const { spawn, spawnSync } = require('node:child_process');
const { EventEmitter } = require('node:events');
const http = require('node:http');
const net = require('node:net');
const fs = require('node:fs');
const path = require('node:path');

function getFreePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.once('error', reject);
    s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
  });
}

function request(port, urlPath, { method = 'GET', token, timeoutMs = 3000 } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: urlPath, method, timeout: timeoutMs,
      headers: token ? { 'X-ClipFactory-Token': token } : {} }, (res) => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => (data += c));
      res.on('end', () => { let json = null; try { json = JSON.parse(data); } catch { /* not json */ } resolve({ status: res.statusCode, json, text: data }); });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
    req.end();
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class BackendManager extends EventEmitter {
  /** @param {{command:string,args:string[],cwd:string,env:object,token:string,logFile?:string,
   *           maxRestarts?:number,restartWindowMs?:number,restartDelayMs?:number,startTimeoutMs?:number,graceMs?:number}} o */
  constructor(o) {
    super();
    this.o = { maxRestarts: 3, restartWindowMs: 120000, restartDelayMs: 1500, startTimeoutMs: 180000, graceMs: 12000, ...o };
    this.port = null;
    this.child = null;
    this.state = 'stopped'; // stopped | starting | ready | restarting | failed
    this.stopping = false;
    this.restarts = [];
    this.tail = [];
    this.logStream = null;
  }

  get token() { return this.o.token; }

  _log(line) {
    this.tail.push(line);
    if (this.tail.length > 200) this.tail.shift();
    if (this.logStream) this.logStream.write(line + '\n');
  }

  lastOutput(n = 40) { return this.tail.slice(-n).join('\n'); }

  _openLog() {
    if (!this.o.logFile || this.logStream) return;
    try {
      fs.mkdirSync(path.dirname(this.o.logFile), { recursive: true });
      try { if (fs.statSync(this.o.logFile).size > 5_000_000) fs.renameSync(this.o.logFile, this.o.logFile + '.1'); } catch { /* first run */ }
      this.logStream = fs.createWriteStream(this.o.logFile, { flags: 'a' });
    } catch { /* logging must never stop the app */ }
  }

  _spawn() {
    this._log(`--- starting backend ${new Date().toISOString()} port ${this.port} ---`);
    const child = spawn(this.o.command, this.o.args, {
      cwd: this.o.cwd,
      env: { ...this.o.env, CLIPFACTORY_PORT: String(this.port) },
      windowsHide: true,           // no console window, ever
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    this.child = child;
    const onData = (buf) => buf.toString('utf8').split(/\r?\n/).filter(Boolean).forEach((l) => this._log(l));
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
    child.once('error', (e) => this._log(`spawn error: ${e.message}`));
    child.once('exit', (code, signal) => {
      this._log(`backend exited code=${code} signal=${signal}`);
      if (this.child === child) this.child = null;
      if (this.stopping) { this.state = 'stopped'; this.emit('stopped'); return; }
      this._onUnexpectedExit(code, signal);
    });
    return child;
  }

  async _onUnexpectedExit(code, signal) {
    const now = Date.now();
    this.restarts = this.restarts.filter((t) => now - t < this.o.restartWindowMs);
    if (this.state === 'starting' || this.state === 'failed') return; // start() is waiting on this child and reports the failure itself
    if (this.restarts.length >= this.o.maxRestarts) {
      this.state = 'failed';
      this.emit('fatal', new Error(`The background engine stopped ${this.restarts.length + 1} times in a row (last exit code ${code ?? signal}).`));
      return;
    }
    this.restarts.push(now);
    this.state = 'restarting';
    this.emit('restarting');
    await sleep(this.o.restartDelayMs);
    if (this.stopping) return;
    try {
      this.state = 'starting';
      this._spawn();
      await this._waitReady();
      this.state = 'ready';
      this.emit('recovered');
    } catch (e) {
      this.state = 'restarting';
      if (this.child) return; // its own exit will come back here
      this.state = 'failed';
      this.emit('fatal', e);
    }
  }

  async _waitReady() {
    const t0 = Date.now();
    while (Date.now() - t0 < this.o.startTimeoutMs) {
      if (!this.child) throw new Error(`The background engine exited while starting.\n${this.lastOutput(15)}`);
      try {
        const r = await request(this.port, '/api/health', { timeoutMs: 1500 });
        if (r.status === 200) return;
      } catch { /* not listening yet */ }
      this.emit('progress', Math.min(0.95, (Date.now() - t0) / 30000));
      await sleep(250);
    }
    throw new Error(`The background engine did not answer within ${Math.round(this.o.startTimeoutMs / 1000)} seconds.\n${this.lastOutput(15)}`);
  }

  async start() {
    if (this.state !== 'stopped' && this.state !== 'failed') throw new Error(`backend is ${this.state}`);
    this.stopping = false;
    this._openLog();
    this.port = await getFreePort();
    this.state = 'starting';
    this._spawn();
    try {
      await this._waitReady();
    } catch (e) {
      this.stopping = true;            // we are killing it on purpose: the exit handler must not "recover" it
      await this._kill();
      this.stopping = false;
      this.state = 'failed';
      throw e;
    }
    this.state = 'ready';
    return this.port;
  }

  api(urlPath, opts = {}) { return request(this.port, urlPath, { token: this.o.token, ...opts }); }

  async _kill() {
    const c = this.child;
    if (!c) return;
    const gone = new Promise((r) => c.once('exit', r));
    if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(c.pid), '/T', '/F'], { windowsHide: true });
    else { try { c.kill('SIGKILL'); } catch { /* gone */ } }
    await Promise.race([gone, sleep(5000)]);
  }

  /** Ask the backend to finish cleanly (jobs are saved and resume next launch), then make sure it — and its llama-server child — are gone. */
  async stop() {
    this.stopping = true;
    const c = this.child;
    if (!c) { this.state = 'stopped'; return { graceful: true }; }
    const exited = new Promise((r) => c.once('exit', () => r(true)));
    try { await this.api('/api/system/shutdown', { method: 'POST', timeoutMs: 2000 }); } catch { /* maybe already dying */ }
    const graceful = await Promise.race([exited, sleep(this.o.graceMs).then(() => false)]);
    if (!graceful) { this._log('backend did not stop in time, forcing'); await this._kill(); await Promise.race([exited, sleep(3000)]); }
    // the llama-server child may outlive a forced kill on some systems; the process tree kill above covers Windows
    this.state = 'stopped';
    if (this.logStream) { this.logStream.end(); this.logStream = null; }
    return { graceful };
  }
}

module.exports = { BackendManager, getFreePort, request };
