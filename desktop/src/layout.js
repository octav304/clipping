'use strict';
/* Where everything lives. Installed layout (Inno Setup copies these next to ClipFactory.exe):
     {app}\ClipFactory.exe  resources\  python\  backend\  ffmpeg\  models\  ui\
   Development layout: the repository itself, with a Python of your choice (CLIPFACTORY_DEV_PYTHON). */
const path = require('node:path');

function resolveLayout({ isPackaged, execPath, repoRoot, platform = process.platform, env = process.env }) {
  if (isPackaged) {
    const root = path.dirname(execPath);
    const exe = (n) => (platform === 'win32' ? `${n}.exe` : n);
    return {
      mode: 'installed',
      root,
      python: path.join(root, 'python', exe('python')),
      backendDir: path.join(root, 'backend'),
      staticDir: path.join(root, 'ui'),
      modelsDir: path.join(root, 'models'),
      ffmpeg: path.join(root, 'ffmpeg', exe('ffmpeg')),
      ffprobe: path.join(root, 'ffmpeg', exe('ffprobe')),
      ytdlp: path.join(root, 'ffmpeg', exe('yt-dlp')),
    };
  }
  return {
    mode: 'development',
    root: repoRoot,
    python: env.CLIPFACTORY_DEV_PYTHON || path.join(repoRoot, '.venv', platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'),
    backendDir: path.join(repoRoot, 'backend'),
    staticDir: path.join(repoRoot, 'backend', 'static'),
    modelsDir: path.join(repoRoot, 'models'),
    ffmpeg: 'ffmpeg',
    ffprobe: 'ffprobe',
    ytdlp: 'yt-dlp',
  };
}

/* Everything the backend needs to know, as environment variables. Offline and local-AI are forced on: the desktop app never calls
   a cloud AI service, whatever keys happen to be set in the user's environment. */
function backendEnv({ layout, dataDir, port, token, base = process.env }) {
  const env = { ...base };
  // never inherit cloud keys / provider choices from the user's machine
  for (const k of Object.keys(env)) if (/^(ANTHROPIC|OPENAI)_/.test(k) || /^CLIPFACTORY_/.test(k)) delete env[k];
  Object.assign(env, {
    CLIPFACTORY_DATA_DIR: dataDir,
    CLIPFACTORY_MODELS_DIR: layout.modelsDir,
    CLIPFACTORY_STATIC_DIR: layout.staticDir,
    CLIPFACTORY_FFMPEG_BIN: layout.ffmpeg,
    CLIPFACTORY_FFPROBE_BIN: layout.ffprobe,
    CLIPFACTORY_YTDLP_BIN: layout.ytdlp,
    CLIPFACTORY_HOST: '127.0.0.1',
    CLIPFACTORY_PORT: String(port),
    CLIPFACTORY_API_TOKEN: token,
    CLIPFACTORY_OFFLINE: '1',
    CLIPFACTORY_LLM_PROVIDER: 'local',
    PYTHONNOUSERSITE: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
    HF_HUB_OFFLINE: '1',
    TRANSFORMERS_OFFLINE: '1',
  });
  if (layout.mode === 'installed') {
    // make the bundled ffmpeg/llama-server DLLs win over anything else on the machine
    env.PATH = [path.dirname(layout.ffmpeg), env.PATH || env.Path || ''].join(path.delimiter);
  }
  return env;
}

module.exports = { resolveLayout, backendEnv };
