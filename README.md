# Clip Factory

> **Windows desktop app:** Clip Factory also ships as a standalone installer (`ClipFactory-Setup.exe`) with everything bundled — no Python, no browser,
> no API keys, fully offline. See [docs/DESKTOP.md](docs/DESKTOP.md) for how it works and [docs/GITHUB_SETUP.md](docs/GITHUB_SETUP.md) to build and download it.
> The installer is only called *verified* when the clean-install workflow in `.github/workflows/build-windows.yml` has passed. The moment-detection model is
> provisional until [docs/BENCHMARK.md](docs/BENCHMARK.md) has been run on Romanian transcripts.


A local, browser-based tool for turning **long videos you are authorised to use** into batches of short, vertical clips for
clipping campaigns: import → transcribe once → find and score the best moments → review → bulk-render 9:16 clips with face-tracked
framing, word-synced captions and a hook title → check campaign requirements → export a ZIP with consistent filenames.

It runs entirely on your computer (one Python process, one port). Nothing is uploaded anywhere except to the AI providers
you choose to configure.

> **Use it only with source material you have the right to clip** (your own, or what a campaign explicitly permits).
> The app asks you to confirm this per source video, and a clip with an unconfirmed source never shows as compliant.

---

## Quick start

**Requirements:** Python 3.10+ and [FFmpeg](https://ffmpeg.org/download.html) (with `ffprobe`) on your `PATH`.
Node.js is **not** needed — the web UI is pre-built in `backend/static`.

```bash
python start.py          # macOS / Linux / Windows
# or: ./start.sh  /  start.bat
```

The first run creates `.venv`, installs dependencies (a few minutes) and opens <http://localhost:8000>.
Later runs start in seconds. Options: `--port 9000`, `--no-browser`, `--reinstall`, `--check`.

Install FFmpeg: macOS `brew install ffmpeg` · Ubuntu/Debian `sudo apt install ffmpeg` · Windows `winget install Gyan.FFmpeg`.

### What needs an API key?

| Feature | Needs | Notes |
|---|---|---|
| Import, proxy, thumbnails, rendering, captions, export, compliance | nothing | FFmpeg only |
| **Transcription** | nothing by default | Local `faster-whisper`; model weights download on first use (`small` ≈ 500 MB). Use `medium`/`large-v3` for good Romanian. Or set `CLIPFACTORY_STT_PROVIDER=openai` + `OPENAI_API_KEY`. |
| **Finding moments** | `ANTHROPIC_API_KEY` **or** `OPENAI_API_KEY` | Any OpenAI-compatible server works via `OPENAI_BASE_URL` (e.g. a local Ollama). Without a key, *Analyze* stops with a clear message. |
| Transcript import (SRT / VTT / JSON) | nothing | Skips Whisper entirely |
| Speaker diarization (better split-screen) | `HF_TOKEN` + `pip install pyannote.audio` | Optional |
| Import from a web page URL | `yt-dlp` installed by you | Direct `.mp4` links work without it |

Copy `.env.example` to `.env` (next to `start.py`) and fill in what you need. **Keys live only in the backend's environment and are
never sent to the browser.** The *Settings* page shows what is configured and what is missing.

A lower-quality, keyword/length-based finder exists (`CLIPFACTORY_LLM_PROVIDER=rules`). It is **never used silently** — you must choose it.

---

## Workflow

1. **Campaigns → New campaign.** Name, creator (used in filenames), duration range, target clip count, aspect ratio, required hashtags /
   mentions, free-text requirements, preset.
2. **Sources.** Drag in videos (streamed to disk, multi-GB is fine), or import by server path / URL. Tick the authorisation box.
   Each video is probed, thumbnailed and given a browser-playable proxy.
   **Autopilot** (button at the top of a campaign) does steps 3–5 for you: transcribe (if needed) → find moments → approve the best →
   render, per video. It needs a transcript source and an LLM like the manual path, and refuses up front if one is missing.
3. **Transcribe** (once per video — the transcript is stored and reused) and **Analyze**. Transcripts are editable; editing bumps a
   revision so affected clips re-render.
4. **Moments.** Ranked candidates with score breakdown, rationale and keyword hints. Trim, approve/reject, preview.
   Keys: `J/K` move, `A` approve, `R` reject, `Space` preview, `X` select. *Approve recommended* picks the top ones.
   You can also cut a moment yourself: open the transcript, click the time of the first and last line, **Create moment** (shown with no AI score).
5. **Generate.** One render job per approved moment, in parallel up to `CLIPFACTORY_RENDER_CONCURRENCY`.
6. **Review.** Clip library with filters, multi-select (shift-range), bulk approve / reject / edit / re-render / apply preset / delete.
   The clip editor has Trim (with **Split at playhead** and **Duplicate as variant**), Captions (incl. per-word editing), Crop & layout,
   Audio, **Music**, **Branding**, Title, Preset and Post & compliance tabs (technical quality check and cover frame live there).
   Unchanged clips are skipped on re-render (content hash).
7. **Export.** Choose clips, an encoding preset (*Upload*, *High quality*, *Small file* — encoder settings only) or advanced resolution / fps /
   codec (H.264 / H.265 / VP9) / quality / audio bitrate. H.264 is the safe choice for uploading; VP9 is written into an `.mp4` file, which many
   players and platforms do not accept. File names come from a template (default `{campaign}_{creator}_clip_{n:03d}`; tokens `{campaign} {creator}
   {title} {source} {date} {n} {id} {score} {duration}`). Optionally add subtitles (`.srt` / `.vtt`, timed to the final clip including removed
   pauses), a cover image (sharpest, best-exposed frame, or the one you pick) and the post text. Output is a single file or a ZIP plus
   `manifest.csv` (including each clip's technical check). Clips are only re-encoded if settings differ from how they were rendered.

### Branding, music and quality checks
* **Branding:** upload a logo (position, size, opacity, whole clip or first seconds) and/or a progress bar that fills as the clip plays.
* **Background music:** upload a track (use only music you may use). It loops to the clip length, is levelled relative to the speech
  (default −18 dB) and **ducks while someone speaks** by the amount you choose (measured to within ±0.3 dB in tests).
* **Technical check** after every render: loudness (LUFS / true peak), black frames, frozen video, long silence, rendered length, missing or
  early-ending audio. Errors make the compliance item *Technical quality check* fail; warnings are shown but do not. It checks technical
  faults only — it cannot judge content or platform rules.
* Logos and tracks are shared files (Settings of each preset/clip); deleting one that is in use asks for confirmation.

### Storage
**Settings → Storage** shows disk use by type and campaign. Cleanup lists exactly what would go (preview first) and can remove renders of
rejected clips, old export files, files nothing refers to and stale temp files. Original videos, approved/pending renders and your
logos/music are never touched.

### Editing presets and caption styles
Five built-in editing presets (Basic, TikTok, Podcast, Split screen, Minimal) and five caption styles (Clean, Bold, Podcast,
Minimal, Viral word-by-word). Save your own under **Presets**. A clip starts from its preset's settings; edits made in the clip
editor override them for that clip, and bulk edits apply the same change to selected clips, one source video, or a whole campaign.

### Compliance checker
Per clip: duration range, aspect ratio, required hashtags/mentions (against the post text), source confirmed, and every free-text
requirement as a **manual checklist**. The app cannot judge things like "no copyrighted music", so those stay *unverified*
until you tick them. A clip is shown as compliant only when **every** check passes.

### Jobs
Everything slow is a persistent job (SQLite): progress is real (FFmpeg `-progress`), jobs can be cancelled (the FFmpeg process is
killed), retried, and **resume automatically after a crash or restart**.

---

## Configuration

All settings are environment variables / `.env` entries — see `.env.example` for the full annotated list.
Most useful: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `CLIPFACTORY_WHISPER_MODEL`, `CLIPFACTORY_RENDER_CONCURRENCY`,
`CLIPFACTORY_PORT`, `CLIPFACTORY_DATA_DIR`.

Data (database, uploads, renders, exports) lives in `./data` by default. Back it up by copying that folder.

**Security:** there is no login. Keep `CLIPFACTORY_HOST=127.0.0.1` (the default) unless you add your own protection.

---

## Verification status — read this

Tested here end to end with **real video files and real FFmpeg** (see `backend/tests/e2e.py`): campaign creation, upload, probe /
thumbnail / proxy, SRT import, moment generation (rule-based mode), approve → render of 1080×1920 clips with face-tracked crop,
blur fallback and split-screen, burned-in captions (incl. Romanian diacritics), silence removal on a real pause, re-render skipping,
compliance reporting, ZIP export with manifest (and H.264 / H.265 / VP9 exports probed for the right codec, size, fps and audio bitrate), kill -9 mid-render followed by automatic resume, and a Playwright sweep of every
UI page plus real UI interactions (create campaign, upload, edit & save, bulk approve/reject/reset, delete). 107 unit tests cover
scoring, sentence splitting, deduplication, cut planning, caption generation, presets, compliance, the job queue — and the newer
features against real FFmpeg output: logo position/opacity and progress-bar growth measured from rendered pixels, music ducking depth
measured in dB, loudness against a tone of known level, black/silence/frozen-frame detection, SRT/VTT timing after silence cuts,
filename templates (including hostile ones), cover-frame choice, database upgrade of an older install, autopilot selection rules,
manual moments, split/duplicate and every storage-cleanup safety rule. The new screens were clicked through in a real browser
(autopilot dialog, transcript → moment, split and duplicate, music/branding tabs, QC panel, export options, storage cleanup preview).

**Implemented but not exercised in the build sandbox** (no model downloads / no API keys / restricted network), so expect to
verify them on your machine:

* Real **Whisper transcription** (faster-whisper and OpenAI) and word-level accuracy on Romanian speech.
* Real **LLM moment detection** (Anthropic / OpenAI-compatible) — prompt and JSON handling are tested against stubs only.
* **pyannote diarization**, **yt-dlp** page imports, the optional **YuNet** face model.
* **Autopilot's transcribe and LLM steps** — the chain was run for real using an imported transcript and the rule-based mode; with a
  missing speech model it fails every dependent step with a clear error. With Whisper and a real LLM it is the same code path as doing it by hand.

## Known limitations

* "Active speaker" is face tracking plus a lower-face-motion heuristic, not audio-visual diarization.
* Face detection uses OpenCV Haar cascades (profile/occluded faces are weaker); fallbacks are the blurred-background layout and a manual crop.
* Word timings from imported SRT/VTT are *estimated* inside each cue (flagged in the UI).
* Scores are an internal prioritisation signal, not a prediction of views.
* Silence/filler removal is deliberately conservative (long pauses, known filler words only).
* Captions use the bundled Inter font (SIL Open Font License, see `backend/assets/fonts/OFL-Inter.txt`); other fonts only work if installed on the machine doing the rendering.
* Music ducking is calibrated for speech-over-music mixes within the range tested (4–20 dB depth); extreme settings may differ by a dB or two.
* Technical checks are advisory measurements (EBU R128 loudness etc.); there are no built-in per-platform length or loudness rules, because
  those change — set your own limits in the campaign.
* Autopilot picks what the analysis *recommends*; it is a first pass for you to review, not a guarantee of quality. Nothing is exported or posted automatically.
* No built-in publishing to social platforms, and no authentication / multi-user support.

---

## Development

```bash
# backend
source .venv/bin/activate          # Windows: .venv\Scripts\activate
cd backend
pip install -r requirements-dev.txt
python -m pytest tests --ignore=tests/e2e.py          # unit tests, no network needed
python -m app.main                                    # API + UI on :8000, docs at /docs

# end-to-end against a running server (generates its own test media)
python tests/make_fixtures.py /tmp/fx
python tests/e2e.py http://localhost:8000 /tmp/fx

# frontend (only needed to change the UI)
cd ../frontend && npm install
NEXT_PUBLIC_API_BASE=http://localhost:8000 npm run dev    # hot reload on :3000
npm run build && rm -rf ../backend/static && cp -r out ../backend/static
```

Layout: `backend/app/{routers,services,jobs}` (API, media/AI/render logic, persistent queue), `frontend/{app,components,lib}`
(Next.js static export), `docs/ARCHITECTURE.md` (design decisions), `docs/openapi.json` (API contract).
