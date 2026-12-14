'use strict';
/* Auto-update architecture.
   The installed app is updated by a small "app-only" installer (no AI models, so ~150 MB instead of ~4 GB) built from the same Inno Setup
   AppId, so it upgrades in place and keeps shortcuts, user data and models. A JSON feed describes the newest release:

     { "version": "1.2.0", "notes": "…", "url": "https://…/ClipFactory-Update-1.2.0.exe", "sha256": "<hex>", "size": 123456789,
       "requiresFullInstall": false, "minimumVersion": "1.0.0" }

   The feed is HTTPS only. The download is verified against sha256 (and the size) before it is ever run; Windows additionally verifies the
   Authenticode signature when the release is signed. Nothing is downloaded or installed without the user's click. If a release changes the
   AI models, the feed sets requiresFullInstall and the app tells the user to run the full installer instead of an app-only update. */
const crypto = require('node:crypto');
const fs = require('node:fs');
const https = require('node:https');
const path = require('node:path');

function parseVersion(v) {
  const m = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?/.exec(String(v).trim());
  if (!m) throw new Error(`bad version: ${v}`);
  return { n: [Number(m[1]), Number(m[2]), Number(m[3])], pre: m[4] || '' };
}

/** -1 / 0 / 1. A pre-release sorts before the same release (1.2.0-beta < 1.2.0). */
function compareVersions(a, b) {
  const x = parseVersion(a), y = parseVersion(b);
  for (let i = 0; i < 3; i++) if (x.n[i] !== y.n[i]) return x.n[i] < y.n[i] ? -1 : 1;
  if (x.pre === y.pre) return 0;
  if (!x.pre) return 1;
  if (!y.pre) return -1;
  return x.pre < y.pre ? -1 : 1;
}

function validateFeed(feed) {
  const problems = [];
  if (!feed || typeof feed !== 'object') return ['feed is not an object'];
  try { parseVersion(feed.version); } catch { problems.push('version missing or invalid'); }
  if (typeof feed.url !== 'string' || !/^https:\/\//i.test(feed.url)) problems.push('url must be https');
  if (typeof feed.sha256 !== 'string' || !/^[0-9a-f]{64}$/i.test(feed.sha256)) problems.push('sha256 missing or invalid');
  if (!Number.isInteger(feed.size) || feed.size <= 0) problems.push('size missing');
  return problems;
}

/** @returns {{status:'up-to-date'|'available'|'needs-full-install'|'invalid', feed?:object, problems?:string[]}} */
function evaluate(currentVersion, feed) {
  const problems = validateFeed(feed);
  if (problems.length) return { status: 'invalid', problems };
  if (compareVersions(feed.version, currentVersion) <= 0) return { status: 'up-to-date', feed };
  if (feed.requiresFullInstall || (feed.minimumVersion && compareVersions(currentVersion, feed.minimumVersion) < 0)) return { status: 'needs-full-install', feed };
  return { status: 'available', feed };
}

function getJson(url, { timeoutMs = 10000, maxBytes = 1_000_000, get = https.get } = {}) {
  return new Promise((resolve, reject) => {
    if (!/^https:\/\//i.test(url)) return reject(new Error('update feed must be https'));
    const req = get(url, { timeout: timeoutMs, headers: { 'User-Agent': 'ClipFactory-Updater' } }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) { res.resume(); return getJson(new URL(res.headers.location, url).toString(), { timeoutMs, maxBytes, get }).then(resolve, reject); }
      if (res.statusCode !== 200) { res.resume(); return reject(new Error(`update feed returned HTTP ${res.statusCode}`)); }
      let size = 0; const chunks = [];
      res.on('data', (c) => { size += c.length; if (size > maxBytes) { req.destroy(new Error('update feed too large')); } else chunks.push(c); });
      res.on('end', () => { try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { reject(new Error('update feed is not valid JSON')); } });
    });
    req.on('timeout', () => req.destroy(new Error('update feed timed out')));
    req.on('error', reject);
  });
}

async function checkForUpdate(feedUrl, currentVersion, opts) {
  if (!feedUrl) return { status: 'disabled' };
  return evaluate(currentVersion, await getJson(feedUrl, opts));
}

function sha256File(file) {
  return new Promise((resolve, reject) => {
    const h = crypto.createHash('sha256');
    fs.createReadStream(file).on('data', (c) => h.update(c)).on('error', reject).on('end', () => resolve(h.digest('hex')));
  });
}

/** Download with progress; the file only gets its final name once size and hash match. */
function download(feed, destDir, { onProgress, get = https.get, redirects = 5 } = {}) {
  fs.mkdirSync(destDir, { recursive: true });
  const name = path.basename(new URL(feed.url).pathname).replace(/[^A-Za-z0-9._-]/g, '_') || `ClipFactory-Update-${feed.version}.exe`;
  const finalPath = path.join(destDir, name);
  const part = finalPath + '.part';
  return new Promise((resolve, reject) => {
    const fetch = (url, left) => {
      const req = get(url, { headers: { 'User-Agent': 'ClipFactory-Updater' } }, (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location && left > 0) { res.resume(); return fetch(new URL(res.headers.location, url).toString(), left - 1); }
        if (res.statusCode !== 200) { res.resume(); return reject(new Error(`download failed: HTTP ${res.statusCode}`)); }
        const out = fs.createWriteStream(part);
        let got = 0;
        res.on('data', (c) => { got += c.length; if (onProgress) onProgress(Math.min(1, got / feed.size)); });
        res.pipe(out);
        out.on('finish', async () => {
          try {
            const st = fs.statSync(part);
            if (st.size !== feed.size) throw new Error(`downloaded ${st.size} bytes, expected ${feed.size}`);
            const actual = await sha256File(part);
            if (actual.toLowerCase() !== feed.sha256.toLowerCase()) throw new Error('the downloaded update does not match its checksum — it was not installed');
            fs.renameSync(part, finalPath);
            resolve(finalPath);
          } catch (e) { fs.rmSync(part, { force: true }); reject(e); }
        });
        res.on('error', reject); out.on('error', reject);
      });
      req.on('error', reject);
    };
    fetch(feed.url, redirects);
  });
}

/** Arguments for the Inno Setup update installer: silent, close the running app, restart it afterwards, never reboot. */
const INSTALLER_ARGS = ['/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS', '/RESTARTAPPLICATIONS'];

module.exports = { parseVersion, compareVersions, validateFeed, evaluate, getJson, checkForUpdate, sha256File, download, INSTALLER_ARGS };
