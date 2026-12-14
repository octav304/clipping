"use client";
import { FileText, Film, Link2, Scissors, Sparkles, Trash2, Upload } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { StageChip, WarnLine } from "@/components/status";
import { Badge, Button, Card, Checkbox, Empty, ErrorBox, Field, Input, Loading, Modal, NumberInput, Select, Switch, Textarea, useAction, useToast } from "@/components/ui";
import { api, url, type AnalyzeOptions, type Campaign, type Segment, type Video } from "@/lib/api";
import { desktop } from "@/lib/desktop";
import { useQuery } from "@/lib/hooks";
import { cn, fmtBytes, fmtTime } from "@/lib/utils";

interface Up { id: number; name: string; frac: number; error?: string; done?: boolean }

export function Sources({ campaign, videos, refetch, goMoments }: { campaign: Campaign; videos: Video[]; refetch: () => void; goMoments: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const [ups, setUps] = useState<Up[]>([]);
  const [drag, setDrag] = useState(false);
  const [more, setMore] = useState(false);
  const [urlTxt, setUrlTxt] = useState("");
  const [pathTxt, setPathTxt] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const { push } = useToast();
  const { run, busy } = useAction();
  const [analyzeFor, setAnalyzeFor] = useState<Video | null>(null);
  const [transcriptFor, setTranscriptFor] = useState<Video | null>(null);
  const n = useRef(0);

  // Desktop app: files are imported straight from where they are (native dialog or drag-and-drop) — no copy through the browser layer, instant for big files.
  const importLocal = useCallback(async (paths: string[]) => {
    for (const p of paths) {
      const id = ++n.current;
      const name = p.split(/[\\/]/).pop() ?? p;
      setUps((u) => [...u, { id, name, frac: 0.5 }]);
      try {
        await api.importPath(campaign.id, p, confirm);
        setUps((u) => u.map((x) => (x.id === id ? { ...x, frac: 1, done: true } : x))); refetch();
        setTimeout(() => setUps((u) => u.filter((x) => x.id !== id)), 2500);
      } catch (e) {
        const msg = (e as Error).message; setUps((u) => u.map((x) => (x.id === id ? { ...x, error: msg } : x))); push(`${name}: ${msg}`, "error");
      }
    }
  }, [campaign.id, confirm, refetch, push]);
  const browse = async () => {
    const d = desktop();
    if (d) { const picked = await d.pickVideos(); if (picked.length) await importLocal(picked); }
    else fileRef.current?.click();
  };
  const dropped = (files: FileList) => {
    const d = desktop();
    const paths = d ? Array.from(files).map((f) => d.pathForFile(f)).filter(Boolean) : [];
    if (d && paths.length === files.length) importLocal(paths); else startUploads(files);
  };

  const startUploads = useCallback((files: FileList | File[]) => {
    for (const f of Array.from(files)) {
      const id = ++n.current;
      setUps((u) => [...u, { id, name: f.name, frac: 0 }]);
      const { promise } = api.uploadVideo(campaign.id, f, (frac) => setUps((u) => u.map((x) => (x.id === id ? { ...x, frac } : x))), confirm);
      promise.then(() => { setUps((u) => u.map((x) => (x.id === id ? { ...x, frac: 1, done: true } : x))); refetch(); setTimeout(() => setUps((u) => u.filter((x) => x.id !== id)), 2500); })
        .catch((e: Error) => { setUps((u) => u.map((x) => (x.id === id ? { ...x, error: e.message } : x))); push(`${f.name}: ${e.message}`, "error"); });
    }
  }, [campaign.id, confirm, refetch, push]);

  return (
    <div className="space-y-5">
      <Card className="p-4">
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); if (e.dataTransfer.files.length) dropped(e.dataTransfer.files); }}
          className={cn("flex flex-col items-center justify-center rounded-lg border border-dashed px-6 py-8 text-center transition-colors", drag ? "border-accent bg-[#0f2219]" : "border-line2")}>
          <Upload className="mb-2 h-6 w-6 text-muted" />
          <div className="text-sm font-medium">Drop videos here, or <button className="text-accent underline-offset-2 hover:underline" onClick={browse}>browse</button></div>
          <div className="mt-1 text-xs text-muted">MP4, MOV, WebM, MKV, M4V · multiple files · large files are streamed to disk</div>
          <input ref={fileRef} type="file" multiple accept=".mp4,.mov,.webm,.mkv,.m4v,video/*" className="hidden" onChange={(e) => { if (e.target.files?.length) startUploads(e.target.files); e.target.value = ""; }} />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <Checkbox checked={confirm} onChange={setConfirm} label={<span>I confirm the video I import is authorised for this campaign{campaign.allowed_source ? <span className="text-muted"> (allowed: {campaign.allowed_source})</span> : null}</span>} />
          <button className="text-xs text-muted hover:text-fg" onClick={() => setMore(!more)}>{more ? "Hide" : "More import options (URL, server path)"}</button>
        </div>
        {!confirm && <p className="mt-1.5 text-[11px] text-[#6b6b73]">Unconfirmed sources are flagged as a failing check in compliance. You can confirm later on each video.</p>}
        {more && (
          <div className="mt-4 grid grid-cols-2 gap-4 border-t border-line pt-4">
            <Field label="Import from URL" hint="Direct video file links work out of the box; other sites need yt-dlp installed. Failures are reported, never faked.">
              <div className="flex gap-2"><Input value={urlTxt} onChange={(e) => setUrlTxt(e.target.value)} placeholder="https://…/video.mp4" />
                <Button disabled={!urlTxt.trim()} loading={busy} onClick={async () => { if (await run(() => api.importUrl(campaign.id, urlTxt.trim(), confirm), "Download queued")) { setUrlTxt(""); refetch(); } }}><Link2 className="h-4 w-4" />Import</Button></div></Field>
            <Field label="Import a file already on this computer" hint="No upload needed — best for very large files. Path as seen by the machine running Clip Factory.">
              <div className="flex gap-2"><Input value={pathTxt} onChange={(e) => setPathTxt(e.target.value)} placeholder="/home/me/videos/episode42.mp4" />
                <Button disabled={!pathTxt.trim()} loading={busy} onClick={async () => { if (await run(() => api.importPath(campaign.id, pathTxt.trim(), confirm), "Imported")) { setPathTxt(""); refetch(); } }}>Import</Button></div></Field>
          </div>
        )}
        {ups.length > 0 && (
          <div className="mt-4 space-y-2">
            {ups.map((u) => (
              <div key={u.id} className="text-xs">
                <div className="mb-1 flex justify-between"><span className="truncate">{u.name}</span><span className={u.error ? "text-danger" : "text-muted"}>{u.error ?? (u.done ? "Uploaded" : `${Math.round(u.frac * 100)}%`)}</span></div>
                <div className="h-1 rounded bg-[#202024]"><div className={cn("h-full rounded", u.error ? "bg-danger" : "bg-accent")} style={{ width: `${u.frac * 100}%` }} /></div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {videos.length === 0 ? <Empty icon={<Film className="h-8 w-8" />} title="No source videos yet" body="Import a long video above. Clip Factory will read its metadata, build a preview, then you can transcribe and find moments." /> : (
        <div className="space-y-3">
          {videos.map((v) => <VideoRow key={v.id} v={v} refetch={refetch} onAnalyze={() => setAnalyzeFor(v)} onTranscript={() => setTranscriptFor(v)} goMoments={goMoments} />)}
        </div>
      )}
      <AnalyzeDialog video={analyzeFor} campaign={campaign} onClose={() => setAnalyzeFor(null)} onStarted={() => { refetch(); }} />
      <TranscriptDialog video={transcriptFor} onClose={() => setTranscriptFor(null)} refetch={refetch} />
    </div>
  );
}

function VideoRow({ v, refetch, onAnalyze, onTranscript, goMoments }: { v: Video; refetch: () => void; onAnalyze: () => void; onTranscript: () => void; goMoments: () => void }) {
  const { run } = useAction();
  const ready = v.import_status === "done";
  const busy = v.analysis_status === "queued" || v.analysis_status === "running" || v.transcript_status === "queued" || v.transcript_status === "running";
  return (
    <Card className="flex gap-4 p-3">
      <div className="h-[84px] w-[150px] shrink-0 overflow-hidden rounded-md bg-black">
        {v.thumbnail_url ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={url(v.thumbnail_url)} alt="" className="h-full w-full object-cover" /> : <div className="flex h-full items-center justify-center text-xs text-muted">{v.import_status === "failed" ? "Import failed" : "Processing…"}</div>}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0"><div className="truncate text-sm font-medium">{v.filename}</div>
            <div className="mt-0.5 text-xs text-muted tabular">{v.duration ? fmtTime(v.duration) : "–"} · {v.width && v.height ? `${v.width}×${v.height}` : "–"}{v.fps ? ` · ${Math.round(v.fps)} fps` : ""} · {fmtBytes(v.size_bytes)}{v.language ? ` · ${v.language}` : ""}{!v.has_audio && v.import_status === "done" ? " · no audio" : ""}</div></div>
          <div className="flex shrink-0 items-center gap-1">
            <Button size="sm" variant="primary" disabled={!ready || busy} onClick={onAnalyze}><Sparkles className="h-3.5 w-3.5" />Find moments</Button>
            <Button size="sm" disabled={!ready} onClick={onTranscript}><FileText className="h-3.5 w-3.5" />Transcript</Button>
            <Button size="icon" variant="ghost" aria-label="Delete video" onClick={() => { if (confirm(`Delete "${v.filename}" and its ${v.clip_count} clip(s)?`)) run(async () => { await api.deleteVideo(v.id); refetch(); }, "Deleted"); }}><Trash2 className="h-4 w-4" /></Button>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <StageChip stage={v.import_status} label="Import" error={v.error} />
          <StageChip stage={v.proxy_status} label="Preview" />
          <StageChip stage={v.transcript_status} label="Transcript" error={v.error} />
          <StageChip stage={v.analysis_status} label="Analysis" error={v.error} />
          {v.candidate_count > 0 && <button onClick={goMoments}><Badge tone="info">{v.candidate_count} moments →</Badge></button>}
          {v.clip_count > 0 && <Badge>{v.clip_count} clips</Badge>}
          <span className="ml-auto"><Switch checked={v.source_confirmed} onChange={(c) => run(async () => { await api.patchVideo(v.id, { source_confirmed: c }); refetch(); })} label={<span className="text-xs text-muted">Source authorised</span>} /></span>
        </div>
        {v.error && (v.import_status === "failed" || v.transcript_status === "failed" || v.analysis_status === "failed") && <div className="mt-2 rounded-md border border-[#522121] bg-[#241212] px-2.5 py-1.5 text-xs text-danger whitespace-pre-wrap">{v.error}</div>}
      </div>
    </Card>
  );
}

function AnalyzeDialog({ video, campaign, onClose, onStarted }: { video: Video | null; campaign: Campaign; onClose: () => void; onStarted: () => void }) {
  const sys = useQuery(["system"], () => api.system(), { enabled: !!video });
  const w = useQuery(["weights"], () => api.weights(), { enabled: !!video });
  const [o, setO] = useState<AnalyzeOptions>({});
  const [lang, setLang] = useState("auto");
  const [rules, setRules] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { run, busy } = useAction();
  const hasT = video?.transcript_status === "done";
  const val = <K extends keyof AnalyzeOptions>(k: K, d: number) => (o[k] as number | undefined) ?? d;
  const noLLM = sys.data && !sys.data.llm.active;
  const go = async () => {
    setErr(null);
    try {
      await api.analyze(video!.id, { ...o, target_clips: val("target_clips", campaign.target_clips), min_duration: val("min_duration", campaign.min_duration),
        max_duration: val("max_duration", campaign.max_duration), preferred_duration: val("preferred_duration", campaign.preferred_duration),
        language: lang === "auto" ? null : lang, llm_provider: rules ? "rules" : null });
      onStarted(); onClose();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  void run; void busy;
  return (
    <Modal open={!!video} onOpenChange={(x) => !x && onClose()} wide title="Find moments" description={video ? `${video.filename} — ${hasT ? "transcript already exists and will be reused" : "will be transcribed first (once), then analysed"}` : undefined}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={go} disabled={!!noLLM && !rules}><Sparkles className="h-4 w-4" />Start analysis</Button></>}>
      <div className="space-y-4">
        {noLLM && !rules && (
          <WarnLine><b>No LLM is configured</b>, so semantic moment detection can't run. Add <code>ANTHROPIC_API_KEY</code> or <code>OPENAI_API_KEY</code> to the <code>.env</code> file next to <code>start.py</code> and restart.
            <div className="mt-2"><Button size="sm" onClick={() => setRules(true)}>Use rule-based mode instead (lower quality)</Button></div></WarnLine>
        )}
        {rules && <WarnLine><b>Rule-based mode:</b> moments are scored from surface features (questions, numbers, story/advice phrases, length) with no real understanding. Expect weaker picks. <button className="underline" onClick={() => setRules(false)}>Switch back</button></WarnLine>}
        {sys.data?.llm.active && <div className="text-xs text-muted">Using <b className="text-fg">{sys.data.llm.active}</b> ({sys.data.llm.active === "anthropic" ? sys.data.llm.anthropic.model : sys.data.llm.openai.model}).</div>}
        <div className="grid grid-cols-3 gap-3">
          <Field label="Target clips"><NumberInput value={val("target_clips", campaign.target_clips)} onChange={(v) => setO({ ...o, target_clips: Math.round(v) })} min={1} max={500} /></Field>
          <Field label="Min score" hint="Below this, moments are not recommended."><NumberInput value={val("min_score", 0)} onChange={(v) => setO({ ...o, min_score: v })} min={0} max={100} /></Field>
          <Field label="Candidates to find" hint="Multiple of the target, so you can choose."><Select value={String(val("oversample", 2.5))} onChange={(e) => setO({ ...o, oversample: Number(e.target.value) })}>{[1.5, 2, 2.5, 3, 4].map((x) => <option key={x} value={x}>{x}×</option>)}</Select></Field>
          <Field label="Min duration (s)"><NumberInput value={val("min_duration", campaign.min_duration)} onChange={(v) => setO({ ...o, min_duration: v })} min={3} /></Field>
          <Field label="Preferred (s)"><NumberInput value={val("preferred_duration", campaign.preferred_duration)} onChange={(v) => setO({ ...o, preferred_duration: v })} min={3} /></Field>
          <Field label="Max duration (s)"><NumberInput value={val("max_duration", campaign.max_duration)} onChange={(v) => setO({ ...o, max_duration: v })} min={3} /></Field>
        </div>
        {!hasT && <Field label="Spoken language"><Select value={lang} onChange={(e) => setLang(e.target.value)}><option value="auto">Detect automatically</option><option value="ro">Romanian</option><option value="en">English</option></Select></Field>}
        {w.data && <div className="text-xs text-muted">Scoring weights: {Object.entries(w.data.weights).map(([k, x]) => `${k} ${Math.round(x * 100)}%`).join(" · ")} — change in Settings.</div>}
        {err && <ErrorBox message={err} />}
      </div>
    </Modal>
  );
}

function TranscriptDialog({ video, onClose, refetch }: { video: Video | null; onClose: () => void; refetch: () => void }) {
  const q = useQuery(["transcript", video?.id], () => api.transcript(video!.id), { enabled: !!video && video.transcript_status === "done", interval: false });
  const [segs, setSegs] = useState<Segment[] | null>(null);
  const [lang, setLang] = useState("auto");
  const { run, busy } = useAction();
  const fileRef = useRef<HTMLInputElement>(null);
  const t = q.data;
  const cur = segs ?? t?.segments ?? [];
  const dirty = segs !== null;
  const has = video?.transcript_status === "done" && t;
  const { push } = useToast();
  const [pick, setPick] = useState<{ from: number; to: number | null } | null>(null);
  const [mTitle, setMTitle] = useState("");
  const [mApprove, setMApprove] = useState(true);
  const clickRow = (i: number) => setPick((p) => (!p || p.to !== null ? { from: i, to: null } : i < p.from ? { from: i, to: null } : { from: p.from, to: i }));
  const range = pick ? { a: Math.min(pick.from, pick.to ?? pick.from), b: Math.max(pick.from, pick.to ?? pick.from) } : null;
  const mStart = range ? (t?.segments[range.a]?.start ?? 0) : 0;
  const mEnd = range ? (t?.segments[range.b]?.end ?? 0) : 0;
  const createMoment = async () => {
    if (!video || !range) return;
    const r = await run(() => api.createMoment(video.id, { start: mStart, end: mEnd, title: mTitle.trim() || undefined, approve: mApprove }));
    if (r) {
      push(`Moment added (${fmtTime(r.start, 1)}–${fmtTime(r.end, 1)}) ${r.status === "approved" ? "and approved — find it under Moments, then Generate." : "— find it under Moments."}`, "success");
      setPick(null); setMTitle(""); refetch();
    }
  };
  const close = () => { setSegs(null); setPick(null); onClose(); };
  return (
    <Modal open={!!video} onOpenChange={(x) => { if (!x) close(); }} wide="xl" title="Transcript" description={video?.filename}
      footer={has ? <><Button onClick={close}>Close</Button><Button variant="primary" disabled={!dirty} loading={busy} onClick={async () => { const r = await run(() => api.saveTranscript(video!.id, cur), "Transcript saved"); if (r) { setSegs(null); q.refetch(); refetch(); } }}>Save edits</Button></> : undefined}>
      {!video ? null : !has ? (
        <div className="space-y-4">
          {video.transcript_status === "running" || video.transcript_status === "queued" ? <p className="text-[13px] text-muted">Transcription is {video.transcript_status}… see the Queue for progress.</p> : (
            <>
              <p className="text-[13px] text-muted">No transcript yet. Run speech-to-text (Whisper — Romanian and English supported), or import an existing SRT / WebVTT / JSON transcript.</p>
              <div className="flex items-end gap-3">
                <Field label="Language" className="w-48"><Select value={lang} onChange={(e) => setLang(e.target.value)}><option value="auto">Detect automatically</option><option value="ro">Romanian</option><option value="en">English</option></Select></Field>
                <Button variant="primary" loading={busy} onClick={async () => { if (await run(() => api.transcribe(video.id, { language: lang === "auto" ? null : lang }), "Transcription queued")) { refetch(); onClose(); } }}>Transcribe</Button>
                <span className="text-xs text-muted">or</span>
                <Button onClick={() => fileRef.current?.click()}>Import SRT / VTT / JSON…</Button>
                <input ref={fileRef} type="file" accept=".srt,.vtt,.json" className="hidden" onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f && await run(() => api.importTranscript(video.id, f, lang === "auto" ? undefined : lang), "Transcript imported")) { refetch(); onClose(); } }} />
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <Badge>{t!.provider}</Badge><Badge>{t!.language ?? "unknown language"}</Badge><span>{t!.segments.length} segments · revision {t!.revision}</span>
            <Button size="sm" variant="ghost" className="ml-auto" onClick={() => fileRef.current?.click()}>Replace with imported file…</Button>
            <input ref={fileRef} type="file" accept=".srt,.vtt,.json" className="hidden" onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f && await run(() => api.importTranscript(video.id, f), "Transcript replaced")) { setSegs(null); q.refetch(); refetch(); } }} />
          </div>
          {t!.word_timing === "estimated" && <WarnLine>Word timings are <b>estimated</b> inside each subtitle cue (imported transcript), so word-by-word captions may be slightly off. Re-transcribe with Whisper for exact timings.</WarnLine>}
          <p className="text-xs text-muted">To cut a moment yourself: click the <b>time</b> of the first line, then the time of the last line.</p>
          <div className="max-h-[44vh] space-y-1.5 overflow-y-auto pr-1">
            {cur.map((s, i) => (
              <div key={s.id ?? i} className={cn("flex gap-3 rounded-md border bg-[#0e0e10] p-2", range && i >= range.a && i <= range.b ? "border-accent" : "border-line")}>
                <button type="button" onClick={() => clickRow(i)} title="Use as the start / end of a moment" className="w-[88px] shrink-0 pt-1.5 text-left text-[11px] text-muted tabular hover:text-accent">{fmtTime(s.start, 1)}<br />{s.speaker ?? ""}</button>
                <Textarea className="min-h-[38px] border-transparent bg-transparent" rows={2} value={s.text}
                  onChange={(e) => setSegs(cur.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
              </div>
            ))}
          </div>
          {range && (
            <div className="flex flex-wrap items-end gap-3 rounded-md border border-accent/50 bg-[#0f2219] p-3">
              <div className="text-[13px]"><div className="font-medium">{fmtTime(mStart, 1)} – {fmtTime(mEnd, 1)} · {(mEnd - mStart).toFixed(0)} s</div>
                <div className="text-xs text-muted">{pick?.to === null ? "Now click the last line." : "Edges move out to whole words."}</div></div>
              <Field label="Title (optional)" className="min-w-[220px] flex-1"><Input value={mTitle} onChange={(e) => setMTitle(e.target.value)} placeholder="First words are used if empty" /></Field>
              <Switch checked={mApprove} onChange={setMApprove} label="Approve" />
              <Button variant="primary" disabled={pick?.to === null || dirty} loading={busy} onClick={createMoment}><Scissors className="h-3.5 w-3.5" />Create moment</Button>
              <Button variant="ghost" onClick={() => setPick(null)}>Clear</Button>
              {dirty && <span className="basis-full text-xs text-warn">Save your transcript edits first.</span>}
            </div>
          )}
          <p className="text-[11px] text-[#6b6b73]">Editing text keeps original word timings when the word count is unchanged; otherwise words are re-spaced across the segment. Clips using this transcript need a re-render afterwards.</p>
        </div>
      )}
    </Modal>
  );
}
