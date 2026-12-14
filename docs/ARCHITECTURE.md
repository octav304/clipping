# Clip Factory — Architecture, Requirements & Plan

## 1. Environment inspected (build sandbox)

| Tool | Result |
|---|---|
| Python | 3.13 |
| Node | 22 (only needed to *build* the UI; not needed to run it) |
| FFmpeg / ffprobe | 6.1 with libass, loudnorm, afftdn, silenceremove, x264, x265, VP9, AAC, Opus |
| Redis | installed, but **not required** (see decision below) |
| CPU / RAM | 2 cores / 8 GB — rendering concurrency defaults to 2 |
| Network | PyPI + npm reachable. HuggingFace and most other hosts are blocked in the sandbox |

Consequences of the sandbox:

* Whisper model weights cannot be downloaded here, so real speech-to-text could **not** be exercised in the build environment. The Whisper providers are fully implemented, but the sandbox tests drive the rest of the pipeline from an *imported transcript* (SRT/VTT/JSON). Nothing is faked: transcription either runs a real provider or fails with a clear error.
* OpenCV 5 ships no Haar cascades and the ONNX face model host was blocked, so face detection uses OpenCV 4.x's bundled Haar cascades behind a `FaceDetector` interface. A stronger model (YuNet) is auto-used if `backend/assets/models/yunet.onnx` exists.

## 2. Architecture

```
 Browser (Next.js static export, Tailwind, shadcn-style components)
        │  /api/*  (same origin, no keys in the browser)
        ▼
 FastAPI ── routers ── services ──┬── SQLite via SQLAlchemy 2 (Postgres-ready)
        │                         ├── Storage abstraction (LocalStorage → S3 later)
        │                         ├── FFmpeg / ffprobe (subprocess, real progress)
        │                         ├── STT providers  (faster-whisper | OpenAI | SRT/VTT import)
        │                         ├── LLM providers  (Anthropic | OpenAI-compatible | explicit rule-based)
        │                         └── OpenCV face detection/tracking
        ▼
 Persistent job queue (DB table) + worker threads
```

### Decision: DB-backed job queue instead of Redis + Celery

The brief prefers Redis + Celery but also demands a simple startup command, no Docker unless necessary, and *resume after restart*. Redis is awkward on Windows and is one more process to babysit. A job table in the database gives persistence, resume-after-restart (`running` → `queued` on boot), cancellation, retries, per-type concurrency limits and real progress, with zero extra services. The queue sits behind a small interface (`jobs/queue.py`), so Celery can replace the worker loop later without touching handlers.

### Decision: the UI ships as a static export served by FastAPI

One process, one port, one command. Node is only needed to rebuild the UI; a prebuilt export is included.

### Pipeline (transcript and analysis are computed once, reused everywhere)

1. **Import** → ffprobe metadata → thumbnail → low-res H.264 *proxy* (browser-playable, used for previews and face sampling).
2. **Transcribe** (once per source) → word-timed transcript stored in DB. Editable.
3. **Analyze** (once per run) → sentences → windowed LLM calls return *sentence ranges* (so clips always start/end on sentence boundaries) + sub-scores → local weighted score → overlap/near-duplicate removal → ranked candidates.
4. **Review** candidates (approve/reject/trim/rename/recategorize, bulk).
5. **Generate** approved candidates → one `render_clip` job each. Only the needed segment is decoded (`-ss/-t` input seek). Face tracking samples only that segment.
6. **Render** = one FFmpeg pass: dynamic-crop / blur / split layout → optional silence/filler cuts → ASS captions + title → loudnorm (+ optional denoise) → x264/AAC.
7. **Review/Export** → compliance checks → single file / selected / ZIP. Export re-encodes only when export settings differ from the render.

### Added later (same architecture, no new services)

* **Autopilot** = three chained jobs per video (`transcribe` → `analyze` → `autopilot_select`) using the existing `depends_on` mechanism, so a
  failure anywhere stops the rest with the real error. `autopilot_select` approves recommended, non-overlapping, still-pending candidates and queues renders.
* **Branding / music** are part of the single FFmpeg graph (`overlay` for the logo, a `color` source scaled over time for the bar,
  `sidechaincompress` for ducking). Ducking threshold is derived from the requested depth (`engine.duck_threshold`) and verified by measurement.
* **Assets** (logos, music) are immutable rows; settings reference `asset_id`, so the render hash stays meaningful.
* **QC** (`services/qc.py`) is one decode pass after each render (`blackdetect`, `freezedetect`, `ebur128`, `silencedetect`) stored on the clip and fed into compliance as check `tech`.
* **Schema upgrades:** `db.ensure_columns()` adds new nullable columns to older databases on startup — no manual migration.
* **Storage manager** (`services/storage_manager.py`) plans before it deletes; only recreatable or unreferenced data is ever a candidate.

## 3. What needs external keys

| Feature | Needs | Notes |
|---|---|---|
| Transcription (local) | nothing (downloads Whisper weights on first use) | CPU works; GPU much faster. Romanian quality: use `medium` or `large-v3` |
| Transcription (cloud) | `OPENAI_API_KEY` | OpenAI whisper-1 with word timestamps |
| Moment detection | `ANTHROPIC_API_KEY` **or** `OPENAI_API_KEY` (any OpenAI-compatible endpoint, incl. local Ollama) | Without a key, analysis fails with a clear message. An explicit, clearly labelled *rule-based* mode exists but is never used silently |
| Speaker diarization | optional `pyannote.audio` + `HF_TOKEN` | Off unless installed |
| URL import | `yt-dlp` (optional, user-installed) | Direct file URLs work without it |

## 4. Technical limitations (honest list)

* "Active speaker" = face tracking + lower-face motion heuristic, not audio-visual diarization.
* Word timestamps from imported SRT/VTT are *estimated* inside each cue (flagged in the UI).
* LLM scores are an internal prioritisation signal, not a virality prediction.
* Silence/filler removal is conservative on purpose (only long gaps, only known filler tokens).
* Haar face detection is weaker than modern detectors on profile/occluded faces; the blur layout and manual crop are the fallbacks.
* Compliance can verify duration, aspect ratio, required tags/mentions (against the post text), and source confirmation. Free-text campaign requirements can only be tracked as a manual checklist — the app never marks them verified on its own.

## 5. Phases

1. Foundation: DB, storage, campaigns, uploads, probe/thumb/proxy, dashboard.
2. AI engine: STT providers, transcript, analysis, scoring, review UI.
3. Production: renderer, reframing, captions, presets, queue.
4. Review/Export: library, editor, bulk ops, ZIP, compliance, resume.
5. Hardening: tests on real video, docs, start script.
