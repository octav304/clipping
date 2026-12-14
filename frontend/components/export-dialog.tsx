"use client";
import { Download, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api, url, type Clip, type ExportInclude, type ExportRec, type ExportSettings } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtBytes } from "@/lib/utils";
import { Button, Checkbox, Field, Input, Modal, NumberInput, Progress, Select, Switch, useAction } from "./ui";

export interface ExportTarget { clip_ids?: number[]; campaign_id?: number; video_id?: number; only_approved?: boolean }

/** Starts an export job and polls it; shows the download link only when the file really exists. */
export function ExportDialog({ open, onOpenChange, target, clips, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; target: ExportTarget; clips?: Clip[]; onDone?: () => void }) {
  const [s, setS] = useState<{ resolution: string; fps: string; codec: string; crf: string; audio_bitrate: string }>({ resolution: "", fps: "", codec: "", crf: "", audio_bitrate: "" });
  const [allowNon, setAllowNon] = useState(true);
  const profiles = useQuery(["export-profiles"], () => api.exportProfiles(), { enabled: open });
  const [profile, setProfile] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [template, setTemplate] = useState("");
  const [tplCheck, setTplCheck] = useState<{ ok: boolean; example?: string; error?: string } | null>(null);
  const [inc, setInc] = useState<ExportInclude>({ srt: false, vtt: false, cover: false, post_text: false });
  const tpl = template.trim() || profiles.data?.default_template || "";
  useEffect(() => {
    if (!open || !tpl) return;
    const t = setTimeout(() => { api.checkTemplate(tpl).then(setTplCheck).catch(() => setTplCheck(null)); }, 300);
    return () => clearTimeout(t);
  }, [tpl, open]);
  const prof = profiles.data?.profiles.find((p) => p.id === profile);
  const sidecars = Object.values(inc).some(Boolean);
  const [rec, setRec] = useState<ExportRec | null>(null);
  const { run, busy } = useAction();
  useEffect(() => { if (open) setRec(null); }, [open]);
  useEffect(() => {
    if (!rec || rec.status === "ready" || rec.status === "failed") return;
    const t = setInterval(async () => { try { const r = await api.exportRec(rec.id); setRec(r); if (r.status === "ready") onDone?.(); } catch { /* keep polling */ } }, 1000);
    return () => clearInterval(t);
  }, [rec, onDone]);

  const notReady = clips?.filter((c) => c.status !== "ready").length ?? 0;
  const notPass = clips?.filter((c) => c.status === "ready" && c.compliance && c.compliance.status !== "pass").length ?? 0;
  const failing = clips?.filter((c) => c.status === "ready" && c.compliance?.status === "fail").length ?? 0;

  const start = async () => {
    const settings: ExportSettings = {};
    if (s.resolution) settings.resolution = Number(s.resolution);
    if (s.fps) settings.fps = Number(s.fps);
    if (s.codec) settings.codec = s.codec as ExportSettings["codec"];
    if (s.crf) settings.crf = Number(s.crf);
    if (s.audio_bitrate) settings.audio_bitrate = s.audio_bitrate;
    if (tplCheck && !tplCheck.ok) return;
    const r = await run(() => api.createExport({ ...target, settings, allow_noncompliant: allowNon, profile: profile || null, filename_template: template.trim() || null, include: inc }));
    if (r) setRec(r);
  };
  const running = rec && (rec.status === "queued" || rec.status === "running");
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Export clips" description="Files are rendered by FFmpeg. If your settings match how a clip was rendered, the file is copied as-is (no re-encode)."
      footer={rec?.status === "ready" ? <Button onClick={() => onOpenChange(false)}>Close</Button> : <><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" onClick={start} loading={busy || !!running} disabled={!!running || tplCheck?.ok === false}>Start export</Button></>}>
      {!rec && (
        <div className="space-y-4">
          <Field label="Preset for the platform you upload to" hint={prof?.description ?? "Pick a ready-made set of encoder settings, or leave on “As rendered”. These only change video encoding; they do not check platform rules such as maximum length."}>
            <Select value={profile} onChange={(e) => setProfile(e.target.value)}><option value="">As rendered (no re-encode)</option>{profiles.data?.profiles.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}</Select></Field>
          <Field label="File names" hint={tplCheck?.ok === false ? undefined : "Tokens: " + (profiles.data?.tokens ?? []).map((t) => `{${t}}`).join(" ") + ". Must contain {n} or {id} so names stay unique."}>
            <Input value={template} onChange={(e) => setTemplate(e.target.value)} placeholder={profiles.data?.default_template ?? ""} aria-invalid={tplCheck?.ok === false} /></Field>
          {tplCheck?.ok === false && <p className="-mt-2 text-xs text-danger">{tplCheck.error}</p>}
          {tplCheck?.ok && <p className="-mt-2 text-xs text-muted">Example: <code className="text-fg">{tplCheck.example}</code></p>}
          <div className="space-y-1.5">
            <div className="text-xs font-medium">Also include next to each video</div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-1.5">
              <Checkbox checked={inc.srt} onChange={(v) => setInc({ ...inc, srt: v })} label="Subtitles (.srt)" />
              <Checkbox checked={inc.vtt} onChange={(v) => setInc({ ...inc, vtt: v })} label="Subtitles (.vtt)" />
              <Checkbox checked={inc.cover} onChange={(v) => setInc({ ...inc, cover: v })} label="Cover image (.jpg)" />
              <Checkbox checked={inc.post_text} onChange={(v) => setInc({ ...inc, post_text: v })} label="Post text (.txt)" />
            </div>
            {sidecars && <p className="text-xs text-muted">Extra files are packed into a ZIP together with the videos. Subtitles match the rendered clip, including removed pauses.</p>}
          </div>
          <button type="button" onClick={() => setAdvanced(!advanced)} className="text-xs text-muted underline-offset-2 hover:text-fg hover:underline">{advanced ? "Hide" : "Show"} advanced encoder settings</button>
          {advanced && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Resolution (short side)"><Select value={s.resolution} onChange={(e) => setS({ ...s, resolution: e.target.value })}><option value="">{prof ? "From preset" : "As rendered"}</option>{[720, 1080, 1440].map((r) => <option key={r} value={r}>{r}p</option>)}</Select></Field>
            <Field label="Frame rate"><Select value={s.fps} onChange={(e) => setS({ ...s, fps: e.target.value })}><option value="">{prof ? "From preset" : "As rendered"}</option>{[24, 25, 30, 60].map((r) => <option key={r} value={r}>{r} fps</option>)}</Select></Field>
            <Field label="Video codec"><Select value={s.codec} onChange={(e) => setS({ ...s, codec: e.target.value })}><option value="">{prof ? "From preset" : "As rendered"}</option><option value="h264">H.264 (most compatible)</option><option value="h265">H.265 / HEVC</option><option value="vp9">VP9 (in .mp4 — fewer players)</option></Select></Field>
            <Field label="Quality (CRF)" hint="Lower = better quality, bigger file. Empty = preset / as rendered."><NumberInput value={Number(s.crf) || 0} min={14} max={35} onChange={(v) => setS({ ...s, crf: String(v) })} /></Field>
            <Field label="Audio bitrate"><Select value={s.audio_bitrate} onChange={(e) => setS({ ...s, audio_bitrate: e.target.value })}><option value="">{prof ? "From preset" : "As rendered"}</option>{["96k", "128k", "192k", "256k", "320k"].map((r) => <option key={r}>{r}</option>)}</Select></Field>
          </div>
          )}
          {clips && (
            <div className="space-y-2 rounded-md border border-line bg-[#0e0e10] p-3 text-[13px]">
              <div>{clips.length - notReady} rendered clip(s) will be exported{notReady > 0 && <span className="text-warn"> · {notReady} not rendered yet will be skipped</span>}.</div>
              {notPass > 0 && (
                <div className="flex items-start gap-2 text-warn"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{notPass} clip(s) are not fully verified against campaign rules{failing > 0 && ` (${failing} failing a check)`}. Review them before posting anything.</span></div>
              )}
              {notPass > 0 && <Switch checked={allowNon} onChange={setAllowNon} label="Include clips that are not fully verified" />}
            </div>
          )}
          <p className="text-xs text-muted">Multiple clips (or extra files) are packed in a ZIP with a manifest.csv that records each clip’s checks.</p>
        </div>
      )}
      {rec && rec.status !== "ready" && rec.status !== "failed" && (
        <div className="space-y-2 py-2"><Progress value={rec.progress} /><div className="text-xs text-muted">{rec.status === "queued" ? "Waiting in queue…" : `Exporting… ${Math.round((rec.progress ?? 0) * 100)}%`}</div></div>
      )}
      {rec?.status === "failed" && <div className="rounded-md border border-[#522121] bg-[#241212] p-3 text-[13px] text-danger">{rec.error ?? "Export failed."}</div>}
      {rec?.status === "ready" && rec.download_url && (
        <div className="flex items-center justify-between gap-3 rounded-md border border-[#1d4733] bg-[#0f2219] p-3">
          <div className="min-w-0"><div className="truncate text-[13px] font-medium">{rec.filename}</div><div className="text-xs text-muted">{rec.clip_ids.length} clip(s) · {fmtBytes(rec.size_bytes)}</div></div>
          <a href={url(rec.download_url)} download><Button variant="primary"><Download className="h-4 w-4" />Download</Button></a>
        </div>
      )}
    </Modal>
  );
}
