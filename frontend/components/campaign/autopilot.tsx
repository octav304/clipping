"use client";
import { Rocket } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { WarnLine } from "@/components/status";
import { Button, Checkbox, ErrorBox, Field, Modal, NumberInput, Select, Switch } from "@/components/ui";
import { api, ApiError, type Campaign, type Video } from "@/lib/api";
import { useQuery } from "@/lib/hooks";

/** One click from imported videos to rendered clips. Every step is a normal job you can watch (and cancel) in the Queue. */
export function Autopilot({ campaign, videos, onStarted }: { campaign: Campaign; videos: Video[]; onStarted: () => void }) {
  const [open, setOpen] = useState(false);
  const ready = videos.filter((v) => v.import_status === "done");
  const [sel, setSel] = useState<number[]>([]);
  const [maxClips, setMaxClips] = useState(campaign.target_clips);
  const [minScore, setMinScore] = useState(0);
  const [generate, setGenerate] = useState(true);
  const [preset, setPreset] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<Awaited<ReturnType<typeof api.autopilot>> | null>(null);
  const presets = useQuery(["presets"], () => api.presets(), { enabled: open });
  const idle = (v: Video) => v.candidate_count === 0 && v.clip_count === 0;
  useEffect(() => { if (open) { setSel(ready.filter(idle).map((v) => v.id)); setErr(null); setRes(null); setMaxClips(campaign.target_clips); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const needsStt = ready.filter((v) => sel.includes(v.id) && v.transcript_status !== "done").length;

  const start = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.autopilot(campaign.id, { video_ids: sel, max_clips_per_video: maxClips || null, min_score: minScore, generate, preset_id: preset ? Number(preset) : null });
      setRes(r); onStarted();
    } catch (e) { setErr(e instanceof ApiError || e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  return (
    <>
      <Button variant="primary" disabled={ready.length === 0} onClick={() => setOpen(true)} title={ready.length ? "Transcribe, find the best moments and render clips automatically" : "Import a video first"}><Rocket className="h-4 w-4" />Autopilot</Button>
      <Modal open={open} onOpenChange={setOpen} title="Autopilot" description="Transcribe → find moments → approve the best → render clips, for each selected video."
        footer={res ? <Button variant="primary" onClick={() => setOpen(false)}>Close</Button> : <><Button onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" loading={busy} disabled={sel.length === 0} onClick={start}><Rocket className="h-4 w-4" />Start for {sel.length} video{sel.length === 1 ? "" : "s"}</Button></>}>
        {res ? (
          <div className="space-y-3 text-[13px]">
            <p>Started for {res.videos.length} video(s) — {res.jobs.length} jobs queued. Work continues in the background, even if you close this page.</p>
            {res.skipped.length > 0 && <WarnLine>Skipped: {res.skipped.map((s) => `video ${s.video_id} (${s.reason})`).join("; ")}</WarnLine>}
            <p className="text-muted">Watch progress in the <Link className="text-accent hover:underline" href="/queue/">Queue</Link>. When it finishes, review the clips in the Clips tab. Nothing is exported automatically.</p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <div className="text-xs font-medium">Videos</div>
              <div className="max-h-40 space-y-1 overflow-y-auto rounded-md border border-line bg-[#0e0e10] p-2">
                {ready.map((v) => (
                  <Checkbox key={v.id} checked={sel.includes(v.id)} onChange={(c) => setSel(c ? [...sel, v.id] : sel.filter((x) => x !== v.id))}
                    label={<span>{v.filename}{!idle(v) && <span className="text-warn"> · already has {v.clip_count} clips / {v.candidate_count} moments</span>}{v.transcript_status === "done" && <span className="text-muted"> · transcript ready</span>}</span>} />
                ))}
              </div>
              {sel.some((id) => !idle(ready.find((v) => v.id === id)!)) && <p className="text-xs text-warn">Videos that already have moments are analysed again; moments you rejected stay rejected, and existing clips are never duplicated.</p>}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Clips per video (at most)" hint="Default: the campaign target."><NumberInput value={maxClips} min={1} max={100} onChange={setMaxClips} /></Field>
              <Field label="Minimum score (0–100)" hint="Moments below this are not auto-approved."><NumberInput value={minScore} min={0} max={100} onChange={setMinScore} /></Field>
              <Field label="Style preset"><Select value={preset} onChange={(e) => setPreset(e.target.value)}><option value="">Campaign default</option>{presets.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
            </div>
            <Switch checked={generate} onChange={setGenerate} label="Render the approved clips right away" />
            {!generate && <p className="-mt-2 text-xs text-muted">Moments are approved but not rendered; use “Generate” in the Moments tab when you are ready.</p>}
            {needsStt > 0 && <p className="text-xs text-muted">{needsStt} video(s) have no transcript yet and will be transcribed first (this can take a while for long videos).</p>}
            {err && <ErrorBox message={err} />}
          </div>
        )}
      </Modal>
    </>
  );
}
