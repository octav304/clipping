/* Typed API client. Same-origin in production (FastAPI serves the UI); NEXT_PUBLIC_API_BASE for dev. */
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";
export const url = (p: string | null | undefined) => (p ? (p.startsWith("http") ? p : API_BASE + p) : "");

// ---------------------------------------------------------------- types
export type Aspect = "9:16" | "1:1" | "4:5" | "16:9";
export interface Campaign {
  id: number; name: string; creator: string; description: string; requirements: string;
  hashtags: string[]; mentions: string[]; min_duration: number; max_duration: number; preferred_duration: number;
  aspect_ratio: Aspect; target_clips: number; preset_id: number | null; allowed_source: string; status: string;
  created_at: string; updated_at: string; video_count: number; clip_count: number; approved_count: number;
  exported_count: number; pending_count: number;
}
export type CampaignInput = Omit<Campaign, "id" | "created_at" | "updated_at" | "video_count" | "clip_count" | "approved_count" | "exported_count" | "pending_count">;

export type Stage = "none" | "queued" | "running" | "done" | "failed";
export interface Video {
  id: number; campaign_id: number; filename: string; origin: string; origin_url: string | null;
  duration: number | null; width: number | null; height: number | null; fps: number | null; size_bytes: number | null;
  has_audio: boolean; language: string | null; import_status: Stage; proxy_status: Stage; transcript_status: Stage;
  analysis_status: Stage; error: string | null; source_confirmed: boolean; created_at: string;
  thumbnail_url: string | null; proxy_url: string | null; video_url: string | null; candidate_count: number;
  clip_count: number; campaign_name: string | null;
}
export interface Word { w: string; s: number; e: number; hl?: boolean }
export interface Segment { id: number | null; start: number; end: number; text: string; speaker: string | null; words: Word[] }
export interface Transcript { id: number; video_id: number; language: string | null; provider: string; model: string; word_timing: string; segments: Segment[]; revision: number; updated_at: string }

export interface ScoreBreakdown {
  dimensions?: Record<string, number>; weights?: Record<string, number>; base?: number;
  penalties?: Record<string, number>; rationale_source?: string; edited_bounds?: boolean;
}
export interface Candidate {
  id: number; video_id: number; campaign_id: number; start: number; end: number; duration: number; title: string;
  category: string; transcript_text: string; keywords: string[]; hook_strength: number; context_completeness: number;
  standalone_quality: number; audience_interest: number; story_structure: number; value_score: number; score: number;
  score_breakdown: ScoreBreakdown; rationale: string; provider: string; recommended: boolean;
  status: "pending" | "approved" | "rejected" | "generated"; created_at: string;
}

export interface EditSettings {
  aspect: string;
  layout: { mode: "auto" | "fill" | "blur" | "split"; track: boolean; zoom: number; blur_strength: number; split_background: "blur" | "black";
    manual: { center_x: number | null; left_x: number | null; right_x: number | null } };
  captions: { enabled: boolean; preset: string; font: string; weight: string; size: number; position_y: number; max_words: number;
    max_lines: number; uppercase: boolean; primary_color: string; highlight_color: string; outline_color: string; outline_width: number;
    shadow: number; box: boolean; box_opacity: number; animation: "none" | "word" | "pop"; keyword_emphasis: boolean };
  title: { enabled: boolean; text: string; duration: number; position_y: number; size: number; color: string; box: boolean };
  audio: { normalize: boolean; target_lufs: number; denoise: boolean; remove_silence: boolean; silence_min: number; silence_keep: number; remove_fillers: boolean };
  encode: { resolution: number; fps: number; codec: string; crf: number; preset: string; audio_bitrate: string };
  branding: {
    logo: { enabled: boolean; asset_id: number | null; position: LogoPosition; size: number; opacity: number; margin: number; show: "always" | "first"; seconds: number };
    progress_bar: { enabled: boolean; color: string; height: number; position: "top" | "bottom"; opacity: number };
  };
  music: { enabled: boolean; asset_id: number | null; level_db: number; duck: boolean; duck_db: number; fade_in: number; fade_out: number };
}
export type LogoPosition = "top_left" | "top_right" | "bottom_left" | "bottom_right" | "center";
export type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? DeepPartial<T[K]> : T[K] };

export type CheckStatus = "pass" | "fail" | "pending" | "manual";
export interface Compliance {
  status: "pass" | "fail" | "unverified"; compliant: boolean; failed: number; unverified: number;
  checks: { id: string; label: string; status: CheckStatus; detail: string }[];
}
export interface QcIssue { id: string; severity: "ok" | "warn" | "error"; label: string; detail: string }
export interface QcReport {
  version: number; checked_at: string; ok: boolean; errors: number; warnings: number; issues: QcIssue[]; duration?: number; error?: string;
  metrics?: { lufs: number | null; lra: number | null; true_peak: number | null; black_total: number; black_longest: number; freeze_longest: number; silence_total: number; silence_longest: number; silence_ratio: number };
}
export interface Clip {
  id: number; campaign_id: number; video_id: number; candidate_id: number | null; number: number; title: string; category: string;
  score: number; start: number; end: number; duration: number; preset_id: number | null; settings: EditSettings;
  caption_words: Word[] | null; post_text: string; status: "queued" | "rendering" | "ready" | "failed" | "cancelled";
  approval: "pending" | "approved" | "rejected"; export_status: "none" | "exported"; out_duration: number | null;
  out_width: number | null; out_height: number | null; out_size: number | null; manual_checks: Record<string, boolean>;
  error: string | null; created_at: string; updated_at: string; thumbnail_url: string | null; video_url: string | null;
  campaign_name: string | null; source_name: string | null; filename: string | null; needs_render: boolean;
  compliance: Compliance | null; job_id: number | null; progress: number | null;
  qc: QcReport | null; cover_time: number | null;
}
export interface Preset { id: number; key: string | null; name: string; description: string; builtin: boolean; settings: DeepPartial<EditSettings> }
export interface Job {
  id: number; type: string; status: "queued" | "running" | "succeeded" | "failed" | "cancelled"; campaign_id: number | null;
  ref_type: string | null; ref_id: number | null; label: string; progress: number; message: string; error: string | null;
  attempts: number; created_at: string; started_at: string | null; finished_at: string | null; depends_on: number | null;
  result: Record<string, unknown>; log?: string;
}
export interface ExportRec {
  id: number; campaign_id: number | null; kind: string; filename: string; clip_ids: number[]; settings: Record<string, unknown>;
  size_bytes: number | null; status: "queued" | "running" | "ready" | "failed"; error: string | null; created_at: string;
  download_url: string | null; job_id: number | null; progress: number | null;
}
export interface Asset { id: number; kind: "logo" | "music"; name: string; size_bytes: number; duration: number | null; width: number | null; height: number | null; in_use: number; url: string }
export interface ExportProfile { id: string; label: string; description: string; settings: ExportSettings }
export interface ExportInclude { srt: boolean; vtt: boolean; cover: boolean; post_text: boolean }
export interface AutopilotOptions { video_ids?: number[]; llm_provider?: string | null; language?: string | null; max_clips_per_video?: number | null; min_score?: number; generate?: boolean; preset_id?: number | null }
export interface StorageUsage {
  categories: Record<string, number>; app_total: number; data_dir: string;
  campaigns: { campaign_id: number; name: string; sources: number; clips: number; exports: number; total: number }[];
  disk: { total: number; free: number; used: number }; reclaimable: Record<string, number>;
}
export interface CleanupPlan { dry_run: true; plan: Record<string, { bytes: number; count: number; items: { label: string; bytes: number }[] }> }
export interface CleanupResult { dry_run: false; freed: number; removed: { kind: string; label: string; bytes: number }[]; errors: { kind: string; label: string; error: string }[] }
export interface ExportSettings { resolution?: number; fps?: number; codec?: "h264" | "h265" | "vp9"; crf?: number; audio_bitrate?: string }
export interface Dashboard {
  stats: { total_projects: number; active_campaigns: number; total_campaigns: number; total_clips: number; approved_clips: number; pending_review: number; failed_jobs: number; exported_clips: number };
  recent_projects: Video[]; queue: Job[]; campaigns: Campaign[];
}
export interface SystemInfo {
  ffmpeg: { ffmpeg: boolean; ffprobe: boolean }; concurrency: Record<string, number>;
  stt: Record<string, { available: boolean; detail: string; selected?: boolean }>;
  llm: { configured: string; active: string | null; problem?: string; anthropic: { available: boolean; model: string };
    openai: { available: boolean; model: string; base_url: string | null }; rules: { available: boolean; detail: string };
    local?: { available: boolean; models: string[]; gpu_build: boolean; detail: string } };
  data_dir: string; database: string; version?: string;
  ai?: { models: { ok: boolean; offline: boolean; problems: string[]; whisper: string[]; llm: string[]; llama_cpu: boolean; llama_cuda: boolean; models_dir: string;
    integrity: { checked: number; problems: string[]; note?: string } };
    hardware: { cpu_name: string; physical_cores: number; ram_mb: number; gpus: { name: string; vram_mb: number }[]; os: string };
    whisper_plan: { device: string; compute_type: string } };
}
export interface AiSelfTest { ok: boolean; error?: string; model?: string; backend?: string; gpu_layers?: number; answer?: string; seconds?: number; integrity?: unknown }
export interface SettingsSchema { defaults: EditSettings; caption_presets: Record<string, Record<string, unknown>>; aspects: string[]; fonts: string[]; weights: string[] }
export interface AnalyzeOptions {
  target_clips?: number; min_duration?: number; max_duration?: number; preferred_duration?: number; min_score?: number;
  oversample?: number; weights?: Record<string, number>; language?: string | null; llm_provider?: string | null; replace_existing?: boolean;
}

// ---------------------------------------------------------------- client
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function detailOf(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x: { loc?: unknown[]; msg?: string }) => `${(x.loc ?? []).slice(1).join(".")}: ${x.msg}`).join("; ");
  }
  return fallback;
}

export async function req<T>(path: string, init: RequestInit & { json?: unknown; params?: Record<string, unknown> } = {}): Promise<T> {
  const { json, params, ...rest } = init;
  let full = API_BASE + path;
  if (params) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
    const s = q.toString();
    if (s) full += "?" + s;
  }
  const headers: Record<string, string> = { ...(rest.headers as Record<string, string>) };
  if (json !== undefined) { headers["Content-Type"] = "application/json"; rest.body = JSON.stringify(json); }
  let res: Response;
  try { res = await fetch(full, { ...rest, headers }); }
  catch { throw new ApiError(0, "Cannot reach the Clip Factory backend. Is it running?"); }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let body: unknown = undefined;
  try { body = text ? JSON.parse(text) : undefined; } catch { /* non-JSON */ }
  if (!res.ok) throw new ApiError(res.status, detailOf(body, `${res.status} ${res.statusText}`));
  return body as T;
}

const get = <T,>(p: string, params?: Record<string, unknown>) => req<T>(p, { params });
const post = <T,>(p: string, json?: unknown, params?: Record<string, unknown>) => req<T>(p, { method: "POST", json: json ?? {}, params });
const patch = <T,>(p: string, json: unknown) => req<T>(p, { method: "PATCH", json });
const put = <T,>(p: string, json: unknown) => req<T>(p, { method: "PUT", json });
const del = <T,>(p: string, params?: Record<string, unknown>) => req<T>(p, { method: "DELETE", params });

/** Multipart upload with real progress (fetch cannot report upload progress). */
export function upload<T>(path: string, file: File, onProgress: (frac: number) => void, params?: Record<string, unknown>): { promise: Promise<T>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<T>((resolve, reject) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params ?? {})) if (v !== undefined) q.set(k, String(v));
    xhr.open("POST", API_BASE + path + (q.toString() ? "?" + q : ""));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError(0, "Upload failed: cannot reach the backend."));
    xhr.onabort = () => reject(new ApiError(0, "Upload cancelled."));
    xhr.onload = () => {
      let body: unknown; try { body = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else reject(new ApiError(xhr.status, detailOf(body, `Upload failed (${xhr.status})`)));
    };
    const fd = new FormData();
    fd.append("file", file);
    xhr.send(fd);
  });
  return { promise, abort: () => xhr.abort() };
}

export const api = {
  dashboard: () => get<Dashboard>("/api/dashboard"),
  system: () => get<SystemInfo>("/api/system"),
  schema: () => get<SettingsSchema>("/api/settings-schema"),
  // campaigns
  campaigns: () => get<Campaign[]>("/api/campaigns"),
  campaign: (id: number) => get<Campaign>(`/api/campaigns/${id}`),
  createCampaign: (b: Partial<CampaignInput>) => post<Campaign>("/api/campaigns", b),
  updateCampaign: (id: number, b: Partial<CampaignInput>) => patch<Campaign>(`/api/campaigns/${id}`, b),
  deleteCampaign: (id: number) => del<void>(`/api/campaigns/${id}`),
  campaignVideos: (id: number) => get<Video[]>(`/api/campaigns/${id}/videos`),
  campaignExports: (id: number) => get<ExportRec[]>(`/api/campaigns/${id}/exports`),
  checklist: (id: number) => get<{ id: string; label: string }[]>(`/api/campaigns/${id}/checklist`),
  // videos
  video: (id: number) => get<Video>(`/api/videos/${id}`),
  patchVideo: (id: number, b: Partial<Pick<Video, "filename" | "source_confirmed" | "language">>) => patch<Video>(`/api/videos/${id}`, b),
  deleteVideo: (id: number) => del<void>(`/api/videos/${id}`),
  importUrl: (cid: number, url: string, source_confirmed: boolean) => post<Video>(`/api/campaigns/${cid}/videos/import-url`, { url, source_confirmed }),
  aiSelfTest: () => post<AiSelfTest>("/api/system/ai/selftest", {}),
  importPath: (cid: number, path: string, source_confirmed: boolean) => post<Video>(`/api/campaigns/${cid}/videos/import-path`, { path, source_confirmed }),
  uploadVideo: (cid: number, f: File, onP: (n: number) => void, confirmed: boolean) => upload<Video>(`/api/campaigns/${cid}/videos`, f, onP, { source_confirmed: confirmed }),
  // transcript / analysis
  transcript: (vid: number) => get<Transcript>(`/api/videos/${vid}/transcript`),
  saveTranscript: (vid: number, segments: Segment[]) => put<Transcript>(`/api/videos/${vid}/transcript`, { segments }),
  transcribe: (vid: number, b: { language?: string | null; force?: boolean; provider?: string | null }) => post<Job>(`/api/videos/${vid}/transcribe`, b),
  importTranscript: (vid: number, f: File, language?: string) => {
    const fd = new FormData(); fd.append("file", f);
    return req<Transcript>(`/api/videos/${vid}/transcript/import`, { method: "POST", body: fd, params: { language } });
  },
  analyze: (vid: number, b: AnalyzeOptions) => post<Job[]>(`/api/videos/${vid}/analyze`, b),
  weights: () => get<{ weights: Record<string, number>; defaults: Record<string, number>; raw_defaults: Record<string, number> }>("/api/analysis/weights"),
  saveWeights: (w: Record<string, number>) => put<{ weights: Record<string, number> }>("/api/analysis/weights", w),
  // candidates
  candidates: (p: Record<string, unknown>) => get<Candidate[]>("/api/candidates", p),
  patchCandidate: (id: number, b: Partial<Pick<Candidate, "start" | "end" | "title" | "category" | "status">>) => patch<Candidate>(`/api/candidates/${id}`, b),
  bulkCandidates: (b: { ids?: number[]; video_id?: number; campaign_id?: number; action: string; min_score?: number }) => post<{ updated: number }>("/api/candidates/bulk", b),
  generate: (b: { candidate_ids?: number[]; campaign_id?: number; video_id?: number; preset_id?: number | null }) => post<Clip[]>("/api/candidates/generate", b),
  // clips
  clips: (p: Record<string, unknown>) => get<Clip[]>("/api/clips", p),
  clip: (id: number) => get<Clip>(`/api/clips/${id}`),
  patchClip: (id: number, b: Record<string, unknown>) => patch<Clip>(`/api/clips/${id}`, b),
  renderClip: (id: number, force = false) => post<Clip>(`/api/clips/${id}/render`, {}, { force }),
  captionWords: (id: number) => get<{ custom: boolean; words: Word[] }>(`/api/clips/${id}/caption-words`),
  regenCaptions: (id: number) => post<Clip>(`/api/clips/${id}/regenerate-captions`),
  deleteClip: (id: number) => del<void>(`/api/clips/${id}`),
  bulkClips: (b: Record<string, unknown>) => post<{ updated: number }>("/api/clips/bulk", b),
  // presets
  presets: () => get<Preset[]>("/api/presets"),
  createPreset: (b: { name: string; description?: string; settings: unknown }) => post<Preset>("/api/presets", b),
  updatePreset: (id: number, b: { name: string; description?: string; settings: unknown }) => put<Preset>(`/api/presets/${id}`, b),
  deletePreset: (id: number) => del<void>(`/api/presets/${id}`),
  // jobs
  jobs: (p: Record<string, unknown>) => get<Job[]>("/api/jobs", p),
  job: (id: number) => get<Job>(`/api/jobs/${id}`),
  cancelJob: (id: number) => post<unknown>(`/api/jobs/${id}/cancel`),
  retryJob: (id: number) => post<unknown>(`/api/jobs/${id}/retry`),
  cancelAll: (p?: Record<string, unknown>) => post<{ cancelled: number }>("/api/jobs/cancel-all", {}, p),
  retryFailed: (p?: Record<string, unknown>) => post<{ retried: number }>("/api/jobs/retry-failed", {}, p),
  clearFinished: () => del<{ deleted: number }>("/api/jobs/finished"),
  // exports
  createExport: (b: { clip_ids?: number[]; campaign_id?: number; video_id?: number; only_approved?: boolean; settings?: ExportSettings; allow_noncompliant?: boolean;
    profile?: string | null; filename_template?: string | null; include?: Partial<ExportInclude> }) => post<ExportRec>("/api/exports", b),
  exportProfiles: () => get<{ profiles: ExportProfile[]; default_template: string; tokens: string[] }>("/api/exports/profiles"),
  checkTemplate: (template: string) => post<{ ok: boolean; example?: string; error?: string }>("/api/exports/check-template", { template }),
  exportRec: (id: number) => get<ExportRec>(`/api/exports/${id}`),
  deleteExport: (id: number) => del<void>(`/api/exports/${id}`),
  // assets (logos, music)
  assets: (kind?: "logo" | "music") => get<Asset[]>("/api/assets", { kind }),
  uploadAsset: (kind: "logo" | "music", f: File, onP: (n: number) => void) => upload<Asset>("/api/assets", f, onP, { kind }),
  deleteAsset: (id: number, force = false) => del<void>(`/api/assets/${id}`, { force: force || undefined }),
  // autopilot, manual moments, split, duplicate
  autopilot: (cid: number, b: AutopilotOptions) => post<{ videos: number[]; jobs: number[]; skipped: { video_id: number; reason: string }[] }>(`/api/campaigns/${cid}/autopilot`, b),
  createMoment: (vid: number, b: { start: number; end: number; title?: string; category?: string; approve?: boolean; snap_to_words?: boolean }) => post<Candidate>(`/api/videos/${vid}/moments`, b),
  splitClip: (id: number, at: number) => post<Clip[]>(`/api/clips/${id}/split`, { at }),
  duplicateClip: (id: number, b: { preset_id?: number | null; title?: string; settings?: unknown }) => post<Clip>(`/api/clips/${id}/duplicate`, b),
  // storage
  storage: () => get<StorageUsage>("/api/storage"),
  cleanup: (b: { kinds: string[]; older_than_days?: number; dry_run: boolean }) => post<CleanupPlan | CleanupResult>("/api/storage/cleanup", b),
};
