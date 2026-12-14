'use strict';
/* Checks run before the window opens. Each problem is written for the user ("what is wrong, what to do"), never as a stack trace. */
const fs = require('node:fs');
const path = require('node:path');

function freeBytes(dir) {
  try { const s = fs.statfsSync(dir); return Number(s.bavail) * Number(s.bsize); } catch { return null; }
}

function checkInstall(layout) {
  const problems = [];
  if (layout.mode !== 'installed') return problems; // development: the developer's own setup
  const need = [
    [layout.python, 'the Python engine'], [layout.backendDir, 'the Clip Factory engine'], [layout.staticDir, 'the user interface'],
    [layout.ffmpeg, 'FFmpeg'], [layout.ffprobe, 'FFprobe'], [path.join(layout.modelsDir, 'manifest.json'), 'the AI model list'],
  ];
  for (const [p, what] of need) if (!fs.existsSync(p)) problems.push({ code: 'missing-file', what, path: p, message: `${what} is missing (${p}). The installation is damaged — please run the Clip Factory installer again.` });
  return problems;
}

function checkDisk(dataDir, minBytes = 2 * 1024 ** 3) {
  const free = freeBytes(dataDir) ?? freeBytes(path.dirname(dataDir));
  if (free !== null && free < minBytes) {
    return [{ code: 'low-disk', message: `Only ${(free / 1024 ** 3).toFixed(1)} GB are free on the drive that stores your projects. Rendering needs several GB — free some space before processing videos.`, fatal: false }];
  }
  return [];
}

function checkWritable(dataDir) {
  try { fs.mkdirSync(dataDir, { recursive: true }); const f = path.join(dataDir, '.write-test'); fs.writeFileSync(f, 'ok'); fs.rmSync(f); return []; }
  catch (e) { return [{ code: 'not-writable', fatal: true, message: `Clip Factory cannot write to its data folder (${dataDir}): ${e.code || e.message}. Check that the folder is not read-only or blocked by security software.` }]; }
}

/** Turns /api/system into user-facing problems. */
function checkSystem(sys) {
  const out = [];
  if (!sys || !sys.ffmpeg || !sys.ffmpeg.ffmpeg || !sys.ffmpeg.ffprobe) out.push({ code: 'ffmpeg', fatal: true, message: 'The video engine (FFmpeg) did not start. Please reinstall Clip Factory.' });
  const ai = sys && sys.ai;
  if (!ai) out.push({ code: 'ai-status', fatal: false, message: 'The AI engine did not report its status.' });
  else if (!ai.models.ok) for (const p of ai.models.problems.concat(ai.models.integrity.problems || [])) out.push({ code: 'ai', fatal: false, message: `AI engine: ${p} Transcription and moment detection will not work until this is fixed — please reinstall Clip Factory.` });
  return out;
}

module.exports = { checkInstall, checkDisk, checkWritable, checkSystem, freeBytes };
