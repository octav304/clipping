'use strict';
/* Clip Factory desktop shell.
   Starts the Python backend as a hidden child process, shows a loading screen while it (and the AI engine) come up, then opens the real
   UI in a native window. Owns: single instance, native dialogs, notifications, crash recovery, graceful shutdown and updates. */
const { app, BrowserWindow, Menu, Notification, dialog, ipcMain, session, shell, crashReporter } = require('electron');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const { BackendManager } = require('./backend');
const { resolveLayout, backendEnv } = require('./layout');
const { JobNotifier } = require('./notifier');
const preflight = require('./preflight');
const updater = require('./updater');

const pkg = require('../package.json');
const APP_ID = pkg.clipFactory.appId;
const VERSION = pkg.version;

app.setName('ClipFactory');
app.setAppUserModelId(APP_ID); // taskbar grouping + notifications on Windows

// ---- paths ----------------------------------------------------------------------------------------------------------------------------
const layout = resolveLayout({ isPackaged: app.isPackaged, execPath: process.execPath, repoRoot: path.resolve(__dirname, '..', '..') });
const userDir = app.getPath('userData');                   // %APPDATA%\ClipFactory
const dataDir = process.env.CLIPFACTORY_DESKTOP_DATA || path.join(userDir, 'data');
const logDir = path.join(dataDir, 'logs');
const settingsFile = path.join(userDir, 'desktop-settings.json');
fs.mkdirSync(logDir, { recursive: true });

crashReporter.start({ uploadToServer: false, productName: 'ClipFactory', compress: true }); // dumps stay on this PC (userData\Crashpad)

const log = (...a) => {
  const line = `${new Date().toISOString()} ${a.map((x) => (x instanceof Error ? x.stack : String(x))).join(' ')}\n`;
  try { fs.appendFileSync(path.join(logDir, 'desktop.log'), line); } catch { /* ignore */ }
  if (!app.isPackaged) process.stdout.write(line);
};

const loadSettings = () => { try { return { autoUpdateCheck: true, ...JSON.parse(fs.readFileSync(settingsFile, 'utf8')) }; } catch { return { autoUpdateCheck: true }; } };
const saveSettings = (s) => { try { fs.writeFileSync(settingsFile, JSON.stringify(s, null, 2)); } catch (e) { log('settings not saved', e); } };
let settings = loadSettings();

// ---- single instance --------------------------------------------------------------------------------------------------------------------
if (!app.requestSingleInstanceLock()) { app.quit(); process.exit(0); }

let splash = null;
let win = null;
let backend = null;
let quitting = false;
let origin = '';
const notifier = new JobNotifier();
let pollTimer = null;

app.on('second-instance', () => { const w = win || splash; if (w) { if (w.isMinimized()) w.restore(); w.show(); w.focus(); } });

// ---- windows ------------------------------------------------------------------------------------------------------------------------------
const iconPath = path.join(__dirname, '..', 'assets', process.platform === 'win32' ? 'icon.ico' : 'icon.png');
const webPrefs = { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false, sandbox: true, webSecurity: true, spellcheck: false };

function showSplash() {
  splash = new BrowserWindow({ width: 520, height: 460, resizable: false, maximizable: false, minimizable: true, frame: false, show: false, backgroundColor: '#0b0b0d',
    icon: fs.existsSync(iconPath) ? iconPath : undefined, title: 'Clip Factory', webPreferences: webPrefs });
  splash.once('ready-to-show', () => splash && splash.show());
  splash.loadFile(path.join(__dirname, 'splash.html'));
  splash.on('closed', () => { splash = null; if (!win && !quitting) quitApp(); });
}
const status = (text) => { log('status:', text); if (splash && !splash.isDestroyed()) splash.webContents.send('splash:status', { text }); };
const showError = (title, error, detail) => {
  log('ERROR:', title, error, detail || '');
  if (!splash || splash.isDestroyed()) showSplash();
  const send = () => splash.webContents.send('splash:status', { error, title, detail });
  if (splash.webContents.isLoading()) splash.webContents.once('did-finish-load', send); else send();
  splash.show();
};

function createMainWindow() {
  win = new BrowserWindow({ width: 1440, height: 900, minWidth: 1100, minHeight: 700, show: false, backgroundColor: '#0b0b0d', title: 'Clip Factory',
    icon: fs.existsSync(iconPath) ? iconPath : undefined, webPreferences: webPrefs });
  win.once('ready-to-show', () => { win.show(); if (splash && !splash.isDestroyed()) { splash.removeAllListeners('closed'); splash.close(); splash = null; } });
  win.on('close', (e) => { if (!quitting) { e.preventDefault(); quitApp(); } });
  win.on('closed', () => { win = null; });

  // Only the local server may be shown in this window; every other link opens in the user's own browser.
  const allowed = (u) => { try { return new URL(u).origin === origin; } catch { return false; } };
  win.webContents.on('will-navigate', (e, u) => { if (!allowed(u) && !u.startsWith('file:')) { e.preventDefault(); if (/^https?:/i.test(u)) shell.openExternal(u); } });
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/i.test(url) && !allowed(url)) shell.openExternal(url); return { action: 'deny' }; });
  win.webContents.on('render-process-gone', async (_e, d) => {
    log('renderer gone', JSON.stringify(d));
    if (quitting) return;
    const r = await dialog.showMessageBox(win, { type: 'error', title: 'Clip Factory', message: 'The window stopped working.', detail: 'Your campaigns, clips and running jobs are safe. Reload to continue.', buttons: ['Reload', 'Quit'], defaultId: 0 });
    if (r.response === 0) win.webContents.reload(); else quitApp(true);
  });
  win.on('unresponsive', async () => {
    const r = await dialog.showMessageBox(win, { type: 'warning', title: 'Clip Factory', message: 'Clip Factory is not responding.', buttons: ['Wait', 'Reload'], defaultId: 0 });
    if (r.response === 1) win.webContents.reload();
  });
  win.webContents.on('did-fail-load', (_e, code, desc, url, isMain) => { if (isMain && code !== -3 && !quitting) { log('load failed', code, desc, url); showBackendLost(); } });
  win.loadURL(`${origin}/`);
}

function showBackendLost(text = 'Reconnecting to the Clip Factory engine…') {
  if (!win || win.isDestroyed()) return;
  const html = `<body style="margin:0;background:#0b0b0d;color:#ececf1;font:15px Segoe UI,system-ui;display:grid;place-items:center;height:100vh"><div style="text-align:center"><div style="font-size:18px;margin-bottom:6px">${text}</div><div style="color:#9a9aa5;font-size:13px">Your work is saved. This usually takes a few seconds.</div></div></body>`;
  win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
}

// ---- backend lifecycle -------------------------------------------------------------------------------------------------------------------
async function startEverything() {
  status('Checking installation…');
  const problems = [...preflight.checkInstall(layout), ...preflight.checkWritable(dataDir)];
  const fatal = problems.find((p) => p.fatal || p.code === 'missing-file');
  if (fatal) return showError('Clip Factory cannot start', fatal.message, problems.map((p) => p.message).join('\n'));
  const lowDisk = preflight.checkDisk(dataDir);

  const token = crypto.randomBytes(32).toString('hex');
  backend = new BackendManager({
    command: layout.python, args: ['-m', 'app.main'], cwd: layout.backendDir, token, logFile: path.join(logDir, 'desktop.log'),
    env: backendEnv({ layout, dataDir, port: 0, token }),
  });
  backend.on('progress', (f) => status(f < 0.3 ? 'Starting the engine…' : 'Loading the AI engine…'));
  backend.on('restarting', () => { log('backend restarting'); showBackendLost(); });
  backend.on('recovered', () => { log('backend recovered'); origin = `http://127.0.0.1:${backend.port}`; setCookie().then(() => win && win.loadURL(`${origin}/`)); });
  backend.on('fatal', (e) => { if (!quitting) showError('The Clip Factory engine stopped', `${e.message}\n\nYour projects are safe. Restart Clip Factory; if this keeps happening, save diagnostics and contact support.`, backend.lastOutput(25)); });

  status('Starting the engine…');
  try { await backend.start(); } catch (e) { return showError('The Clip Factory engine did not start', 'Clip Factory could not start its background engine.', e.message); }
  origin = `http://127.0.0.1:${backend.port}`;

  status('Checking video and AI components…');
  let sys = null;
  try { sys = (await backend.api('/api/system', { timeoutMs: 20000 })).json; } catch (e) { log('system check failed', e); }
  const sysProblems = preflight.checkSystem(sys).concat(lowDisk);
  if (sysProblems.some((p) => p.fatal)) return showError('Clip Factory cannot start', sysProblems.find((p) => p.fatal).message, sysProblems.map((p) => p.message).join('\n'));
  if (sysProblems.length) pendingWarnings = sysProblems.map((p) => p.message);

  await setCookie();
  status('Opening your workspace…');
  createMainWindow();
  startJobWatcher();
  if (pendingWarnings.length) { const w = pendingWarnings.join('\n\n'); pendingWarnings = []; win.once('show', () => dialog.showMessageBox(win, { type: 'warning', title: 'Clip Factory', message: 'Clip Factory started, but something needs attention.', detail: w })); }
  scheduleUpdateCheck();
}
let pendingWarnings = [];

async function setCookie() {
  await session.defaultSession.cookies.set({ url: origin, name: 'cf_token', value: backend.token, httpOnly: true, sameSite: 'strict' });
}

// ---- notifications --------------------------------------------------------------------------------------------------------------------
function startJobWatcher() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (quitting || !backend || backend.state !== 'ready') return;
    try {
      const r = await backend.api('/api/jobs?limit=100', { timeoutMs: 4000 });
      const jobs = Array.isArray(r.json) ? r.json : (r.json && r.json.items) || [];
      const events = notifier.update(jobs);
      if (win && win.isFocused()) return;           // the user is looking at it — notifications would just be noise
      for (const ev of events) if (Notification.isSupported()) { const n = new Notification({ title: ev.title, body: ev.body, icon: fs.existsSync(iconPath) ? iconPath : undefined }); n.on('click', () => { if (win) { win.show(); win.focus(); } }); n.show(); }
    } catch { /* backend busy or restarting */ }
  }, 4000);
}

// ---- quitting ---------------------------------------------------------------------------------------------------------------------------------
async function runningJobs() {
  try { const r = await backend.api('/api/jobs?status=running&limit=50', { timeoutMs: 2500 }); return Array.isArray(r.json) ? r.json.length : 0; } catch { return 0; }
}

async function quitApp(force = false) {
  if (quitting) return;
  if (!force && backend && backend.state === 'ready') {
    const n = await runningJobs();
    if (n > 0) {
      const r = await dialog.showMessageBox(win || undefined, { type: 'question', title: 'Clip Factory', buttons: ['Keep working', 'Quit'], defaultId: 0, cancelId: 0,
        message: `${n} job${n > 1 ? 's are' : ' is'} still running.`, detail: 'If you quit now they will stop and continue from where they left off the next time you open Clip Factory.' });
      if (r.response === 0) return;
    }
  }
  quitting = true;
  clearInterval(pollTimer);
  status('Saving and shutting down…');
  if (win && !win.isDestroyed()) win.hide();
  try { if (backend) { const r = await backend.stop(); log('backend stopped, graceful =', r.graceful); } } catch (e) { log('stop failed', e); }
  app.exit(0);
}
app.on('before-quit', (e) => { if (!quitting) { e.preventDefault(); quitApp(); } });
app.on('window-all-closed', () => { if (!quitting) quitApp(); });

// ---- IPC -----------------------------------------------------------------------------------------------------------------------------------
const trusted = (e) => { try { return new URL(e.senderFrame.url).origin === origin || e.senderFrame.url.startsWith('file:'); } catch { return false; } };
ipcMain.on('app:version', (e) => { e.returnValue = VERSION; });
ipcMain.handle('dialog:pick-videos', async (e) => {
  if (!trusted(e)) return [];
  // Automation hook used by the installer test: lets a script "choose" files without a human clicking a native dialog.
  if (process.env.CLIPFACTORY_TEST_PICK) { try { return JSON.parse(process.env.CLIPFACTORY_TEST_PICK).filter((p) => typeof p === 'string'); } catch { return []; } }
  const r = await dialog.showOpenDialog(win, { title: 'Choose videos', properties: ['openFile', 'multiSelections'],
    filters: [{ name: 'Videos', extensions: ['mp4', 'mov', 'mkv', 'webm', 'm4v', 'avi'] }, { name: 'All files', extensions: ['*'] }] });
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle('dialog:pick-folder', async (e) => { if (!trusted(e)) return null; const r = await dialog.showOpenDialog(win, { properties: ['openDirectory'] }); return r.canceled ? null : r.filePaths[0]; });
ipcMain.handle('shell:open-path', async (e, p) => { if (!trusted(e)) return 'not allowed'; return shell.openPath(p); });
ipcMain.on('shell:show-in-folder', (e, p) => { if (trusted(e)) shell.showItemInFolder(p); });
ipcMain.on('app:notify', (e, title, body) => { if (trusted(e) && Notification.isSupported()) new Notification({ title: String(title).slice(0, 80), body: String(body).slice(0, 240) }).show(); });
ipcMain.handle('app:save-diagnostics', (e) => (trusted(e) ? saveDiagnostics() : null));
ipcMain.on('shell:action', (e, name) => {
  if (name === 'retry') { app.relaunch(); quitApp(true); }
  else if (name === 'diagnostics') saveDiagnostics();
  else if (name === 'logs') shell.openPath(logDir);
  else if (name === 'quit') quitApp(true);
});

async function saveDiagnostics() {
  const r = await dialog.showSaveDialog(win || splash || undefined, { title: 'Save diagnostics', defaultPath: path.join(app.getPath('documents'), `clipfactory-diagnostics-${new Date().toISOString().slice(0, 10)}.zip`), filters: [{ name: 'Zip', extensions: ['zip'] }] });
  if (r.canceled || !r.filePath) return null;
  try {
    if (backend && backend.state === 'ready') {
      const res = await new Promise((resolve, reject) => { require('node:http').get({ host: '127.0.0.1', port: backend.port, path: '/api/system/diagnostics', headers: { 'X-ClipFactory-Token': backend.token } }, (x) => { const c = []; x.on('data', (d) => c.push(d)); x.on('end', () => resolve(Buffer.concat(c))); }).on('error', reject); });
      fs.writeFileSync(r.filePath, res);
    } else {   // engine is down: package what we have on disk
      const lines = ['Clip Factory desktop log (engine was not running)', '', fs.existsSync(path.join(logDir, 'desktop.log')) ? fs.readFileSync(path.join(logDir, 'desktop.log'), 'utf8').slice(-200000) : ''];
      fs.writeFileSync(r.filePath.replace(/\.zip$/i, '') + '.txt', lines.join('\n'));
    }
    shell.showItemInFolder(r.filePath);
    return r.filePath;
  } catch (e) { dialog.showErrorBox('Clip Factory', `Could not save diagnostics: ${e.message}`); return null; }
}

// ---- updates --------------------------------------------------------------------------------------------------------------------------------
let updateBusy = false;
async function checkUpdates(manual) {
  if (updateBusy) return;
  const feedUrl = process.env.CLIPFACTORY_UPDATE_FEED || pkg.clipFactory.updateFeed;
  if (!feedUrl) { if (manual) dialog.showMessageBox(win, { type: 'info', title: 'Clip Factory', message: 'Updates are not configured for this build.', detail: `You are running version ${VERSION}.` }); return; }
  updateBusy = true;
  try {
    const res = await updater.checkForUpdate(feedUrl, VERSION);
    if (res.status === 'up-to-date') { if (manual) dialog.showMessageBox(win, { type: 'info', title: 'Clip Factory', message: 'You have the latest version.', detail: `Version ${VERSION}` }); return; }
    if (res.status === 'invalid') { log('update feed invalid', res.problems); if (manual) dialog.showErrorBox('Clip Factory', 'The update information is invalid, so nothing was installed.'); return; }
    if (res.status === 'needs-full-install') {
      const r = await dialog.showMessageBox(win, { type: 'info', title: 'Clip Factory', message: `Version ${res.feed.version} is available.`, detail: 'This release changes the AI models, so it needs the full installer.', buttons: ['Open download page', 'Later'], defaultId: 1 });
      if (r.response === 0 && res.feed.pageUrl && /^https:/.test(res.feed.pageUrl)) shell.openExternal(res.feed.pageUrl);
      return;
    }
    if (res.status === 'available') {
      const mb = Math.round(res.feed.size / 1048576);
      const r = await dialog.showMessageBox(win, { type: 'question', title: 'Clip Factory update', message: `Version ${res.feed.version} is available (you have ${VERSION}).`,
        detail: `${res.feed.notes || ''}\n\nDownload size: ${mb} MB. Your campaigns, projects and settings are kept.`.trim(), buttons: ['Download and install', 'Later'], defaultId: 0, cancelId: 1 });
      if (r.response !== 0) return;
      status('Downloading update…');
      win && win.setProgressBar(0.01);
      const file = await updater.download(res.feed, path.join(userDir, 'updates'), { onProgress: (f) => win && !win.isDestroyed() && win.setProgressBar(f) });
      win && win.setProgressBar(-1);
      const go = await dialog.showMessageBox(win, { type: 'question', title: 'Clip Factory update', message: 'The update is ready.', detail: 'Clip Factory will close, install the update and open again.', buttons: ['Install now', 'Later'], defaultId: 0, cancelId: 1 });
      if (go.response !== 0) return;
      require('node:child_process').spawn(file, updater.INSTALLER_ARGS, { detached: true, stdio: 'ignore', windowsHide: false }).unref();
      quitApp(true);
    }
  } catch (e) {
    log('update check failed', e);
    if (manual) dialog.showErrorBox('Clip Factory', `Could not check for updates: ${e.message}`);
  } finally { updateBusy = false; if (win) win.setProgressBar(-1); }
}
function scheduleUpdateCheck() { if (settings.autoUpdateCheck) setTimeout(() => checkUpdates(false), 30000).unref(); }

// ---- menu ---------------------------------------------------------------------------------------------------------------------------------
function buildMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'File', submenu: [{ label: 'Open data folder', click: () => shell.openPath(dataDir) }, { type: 'separator' }, { label: 'Exit', accelerator: 'Alt+F4', click: () => quitApp() }] },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'togglefullscreen' }, { type: 'separator' }, { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, ...(app.isPackaged ? [] : [{ role: 'toggleDevTools' }])] },
    { label: 'Help', submenu: [
      { label: 'Check for updates…', click: () => checkUpdates(true) },
      { label: 'Check for updates automatically', type: 'checkbox', checked: settings.autoUpdateCheck, click: (i) => { settings.autoUpdateCheck = i.checked; saveSettings(settings); } },
      { type: 'separator' },
      { label: 'Save diagnostics…', click: saveDiagnostics }, { label: 'Open logs folder', click: () => shell.openPath(logDir) }, { type: 'separator' },
      { label: `About Clip Factory ${VERSION}`, click: () => dialog.showMessageBox(win, { type: 'info', title: 'Clip Factory', message: `Clip Factory ${VERSION}`, detail: `Everything runs on this computer — no accounts, no API keys, no uploads.\n\nData: ${dataDir}\nElectron ${process.versions.electron} · Chromium ${process.versions.chrome}` }) },
    ] },
  ]));
}

// ---- crash safety nets ------------------------------------------------------------------------------------------------------------------
process.on('uncaughtException', (e) => { log('uncaughtException', e); try { dialog.showErrorBox('Clip Factory', `An unexpected error occurred:\n${e.message}\n\nYour projects are safe. Details were saved to the log.`); } catch { /* ignore */ } });
process.on('unhandledRejection', (e) => log('unhandledRejection', e instanceof Error ? e : String(e)));
app.on('child-process-gone', (_e, d) => log('child process gone', JSON.stringify(d)));

// ---- go -------------------------------------------------------------------------------------------------------------------------------------
app.whenReady().then(() => {
  buildMenu();
  showSplash();
  return startEverything();
}).catch((e) => showError('Clip Factory could not start', e.message, e.stack));
