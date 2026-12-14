# Clip Factory for Windows — how the desktop app works

## Why this design (and not a wrapped web page)
The app is three cooperating parts, all installed side by side in `%LOCALAPPDATA%\Programs\Clip Factory` (or Program Files for an all-users install):

| Part | What it is |
|---|---|
| `ClipFactory.exe` | Electron shell: windows, native dialogs, notifications, start/stop/recover of the engine, updates, crash handling |
| `python\` + `backend\` | the unchanged FastAPI/FFmpeg/AI backend on an **embedded Python** with pre-installed wheels |
| `ffmpeg\`, `models\`, `ui\` | FFmpeg/FFprobe, the AI models + llama.cpp engines, the built web UI |

Alternatives considered: *PyInstaller-bundling the backend* (rejected: onnxruntime/ctranslate2/OpenCV DLL discovery and antivirus false positives are a recurring source of breakage) and
*a single NSIS installer* (rejected: NSIS cannot exceed ~2 GB; Inno Setup supports multi-part installers).

## Launch sequence
1. Single-instance lock (a second double-click just focuses the first window).
2. Splash window → pre-flight: installation files present, data folder writable, free disk space.
3. Start the backend hidden (no console, `CREATE_NO_WINDOW` also forced for FFmpeg/ffprobe children) on a **random free port bound to 127.0.0.1**, with a **per-launch secret token**
   (only the app window holds it, as an HttpOnly cookie; other programs on the PC get HTTP 401).
4. Wait for `/api/health`, then `/api/system`: FFmpeg ok? Whisper + language model + llama.cpp present and checksums intact? Problems are shown in plain words, not stack traces.
5. Open the main window on the local UI.

Environment forced by the shell: `CLIPFACTORY_OFFLINE=1`, local AI only, `ANTHROPIC_*`/`OPENAI_*` variables from the user's machine are removed. Nothing in the app calls the internet except the optional update check (which can be turned off in *Help*, and which fails silently when offline).

## Closing, crashes, recovery
* Closing the window asks the backend to stop (`POST /api/system/shutdown`); it finishes cleanly, then the AI server and FFmpeg are stopped (process-tree kill as a last resort).
  If jobs are running you are asked first; quitting anyway is safe — **unfinished jobs resume on the next launch** (the job queue is stored in the database).
* Backend dies → the window shows "reconnecting", the engine restarts automatically (up to 3 times in 2 minutes), the UI reloads. After that the error page offers *Save diagnostics*.
* Window (renderer) crashes or hangs → offered reload; your data is untouched.
* Electron/Chromium crash dumps stay on the PC (`%APPDATA%\ClipFactory\Crashpad`); nothing is uploaded. *Help → Save diagnostics* writes a zip (logs, versions, hardware, job errors; no videos, no keys) you can send to support.

## Data
`%APPDATA%\ClipFactory\data` — database, imported videos, renders, exports, logs. Kept on update and on uninstall (the uninstaller asks; `/PURGEDATA` deletes it silently).

## Native integration
Open-file dialogs (videos are imported in place — instant even for huge files; drag-and-drop too), notifications for finished/failed transcription, analysis, renders and exports (only when the window is not focused),
taskbar progress for updates, app icon, Start Menu + desktop shortcuts, "Apps & features" uninstall entry, version info on `ClipFactory.exe`.

## AI
Whisper `large-v3-turbo` (speech to text) and a quantised local LLM for moment detection (default `gemma-3-4b-it`, **provisional** until the benchmark in `docs/BENCHMARK.md` is run), run by llama.cpp.
Hardware is detected at start: CUDA build + GPU offload when an NVIDIA GPU with enough VRAM is present, otherwise CPU threads sized to the physical cores. Transcripts are analysed in overlapping 7-minute windows,
each moment is scored on hook, standalone context, story, interest, value and emotional impact, and a second ranking pass re-orders the finalists with **zero-sum** adjustments (it never raises the overall score level).
Results record which engine produced them; the rule-based finder is never presented as a model result, and is only used when you choose it.

## Building and verifying
See `docs/GITHUB_SETUP.md`. Local development: `cd desktop && npm install && npm start` uses the repository's Python venv and `backend/static` (run `npm run build` in `frontend` first).
