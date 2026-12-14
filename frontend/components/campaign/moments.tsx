"use client";
import { Check, ChevronDown, ChevronRight, Film, Play, Sparkles, Star, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CATEGORIES } from "@/components/clip-library";
import { ScoreBadge } from "@/components/status";
import { Badge, Button, Card, Checkbox, Empty, ErrorBox, Field, Input, Loading, Select, useAction } from "@/components/ui";
import { api, url, type Candidate, type Campaign, type Video } from "@/lib/api";
import { useQuery, useSelection } from "@/lib/hooks";
import { cn, fmtTime, parseTime } from "@/lib/utils";

const DIM_LABEL: Record<string, string> = { emotion: "Emotional impact", hook: "Hook strength", standalone: "Standalone context", interest: "Audience interest", story: "Story structure", value: "Emotional / informational value" };

export function Moments({ campaign, videos, goClips }: { campaign: Campaign; videos: Video[]; goClips: () => void }) {
  const [f, setF] = useState({ video: "", status: "", minScore: "", category: "", sort: "score" });
  const analysing = videos.some((v) => v.analysis_status === "queued" || v.analysis_status === "running" || v.transcript_status === "running" || v.transcript_status === "queued");
  const params = useMemo(() => ({ campaign_id: campaign.id, video_id: f.video || undefined, status: f.status || undefined, min_score: f.minScore || undefined, category: f.category || undefined, sort: f.sort }), [campaign.id, f]);
  const q = useQuery(["cands", params], () => api.candidates(params), { interval: analysing ? 2500 : false });
  const cands = q.data ?? [];
  const order = useMemo(() => cands.map((c) => c.id), [cands]);
  const { sel, toggle, clear, setAll } = useSelection(order);
  const presets = useQuery(["presets"], () => api.presets());
  const [presetId, setPresetId] = useState<string>(campaign.preset_id ? String(campaign.preset_id) : "");
  const [open, setOpen] = useState<number | null>(null);
  const [focus, setFocus] = useState(0);
  const { run, busy } = useAction();
  const videoById = useMemo(() => new Map(videos.map((v) => [v.id, v])), [videos]);
  const approvedCount = cands.filter((c) => c.status === "approved").length;
  const root = useRef<HTMLDivElement>(null);

  const update = useCallback((id: number, patch: Parameters<typeof api.patchCandidate>[1]) =>
    run(async () => { const r = await api.patchCandidate(id, patch); q.setData((q.data ?? []).map((c) => (c.id === id ? r : c))); }), [run, q]);
  const bulk = (action: string, extra: Record<string, unknown> = {}) => run(async () => { const r = await api.bulkCandidates({ action, ...extra }); await q.refetch(); return r; });

  // keyboard: j/k move, a approve, r reject, space toggles preview, x select
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || e.metaKey || e.ctrlKey) return;
      const c = cands[focus];
      if (e.key === "j") { setFocus((i) => Math.min(cands.length - 1, i + 1)); e.preventDefault(); }
      else if (e.key === "k") { setFocus((i) => Math.max(0, i - 1)); e.preventDefault(); }
      else if (c && c.status !== "generated" && e.key === "a") update(c.id, { status: c.status === "approved" ? "pending" : "approved" });
      else if (c && c.status !== "generated" && e.key === "r") update(c.id, { status: c.status === "rejected" ? "pending" : "rejected" });
      else if (c && e.key === " ") { setOpen((o) => (o === c.id ? null : c.id)); e.preventDefault(); }
      else if (c && e.key === "x") toggle(c.id, false);
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [cands, focus, update, toggle]);
  useEffect(() => { document.getElementById(`cand-${cands[focus]?.id}`)?.scrollIntoView({ block: "nearest" }); }, [focus, cands]);

  const selIds = [...sel];
  const generate = async () => {
    const r = await run(() => api.generate({ campaign_id: campaign.id, preset_id: presetId ? Number(presetId) : null }), undefined);
    if (r) { q.refetch(); goClips(); }
  };

  if (q.loading && !q.data) return <Loading />;
  if (q.error && !q.data) return <ErrorBox message={q.error} onRetry={q.refetch} />;
  const noneAtAll = cands.length === 0 && !f.video && !f.status && !f.minScore && !f.category;

  return (
    <div ref={root} className="pb-16">
      {noneAtAll ? (
        <Empty icon={<Sparkles className="h-8 w-8" />} title={analysing ? "Analysing your video…" : "No moments found yet"} body={analysing ? "Candidates appear here as soon as the analysis finishes. Progress is on the Queue page." : "Go to Sources and press “Find moments” on a video."} />
      ) : (
        <>
          <Card className="mb-3 flex flex-wrap items-end gap-2.5 p-3">
            <Field label="Source video" className="w-48"><Select value={f.video} onChange={(e) => setF({ ...f, video: e.target.value })}><option value="">All videos</option>{videos.map((v) => <option key={v.id} value={v.id}>{v.filename}</option>)}</Select></Field>
            <Field label="Status" className="w-36"><Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">Any</option><option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="generated">Generated</option></Select></Field>
            <Field label="Category" className="w-36"><Select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}><option value="">Any</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</Select></Field>
            <Field label="Min score" className="w-24"><Input type="number" min={0} max={100} value={f.minScore} onChange={(e) => setF({ ...f, minScore: e.target.value })} /></Field>
            <Field label="Sort" className="w-32"><Select value={f.sort} onChange={(e) => setF({ ...f, sort: e.target.value })}><option value="score">Best first</option><option value="time">Timeline</option></Select></Field>
            <div className="ml-auto flex flex-wrap items-end gap-2">
              <Button size="sm" onClick={() => bulk("approve_recommended", { campaign_id: campaign.id })} disabled={busy}><Star className="h-3.5 w-3.5" />Approve recommended</Button>
              <Field label="Preset"><Select className="h-7 w-36 text-xs" value={presetId} onChange={(e) => setPresetId(e.target.value)}><option value="">Campaign default</option>{presets.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
              <Button variant="primary" disabled={approvedCount === 0 || busy} loading={busy} onClick={generate}><Film className="h-4 w-4" />Generate {approvedCount} approved clip{approvedCount === 1 ? "" : "s"}</Button>
            </div>
          </Card>
          <div className="mb-2 flex items-center justify-between text-xs text-muted">
            <span>{cands.length} moment(s) · {approvedCount} approved · <Badge tone="good" className="mx-1"><Star className="h-3 w-3" />recommended</Badge> = inside your target of {campaign.target_clips} · keys: <b>J/K</b> move, <b>A</b> approve, <b>R</b> reject, <b>Space</b> preview, <b>X</b> select</span>
            <button className="hover:text-fg" onClick={() => (sel.size === cands.length ? clear() : setAll(order))}>{sel.size === cands.length ? "Clear selection" : "Select all"}</button>
          </div>
          <div className="space-y-2">
            {cands.map((c, i) => (
              <Row key={c.id} c={c} video={videoById.get(c.video_id)} focused={i === focus} selected={sel.has(c.id)} expanded={open === c.id}
                onFocus={() => setFocus(i)} onSelect={(shift) => toggle(c.id, shift)} onToggle={() => setOpen(open === c.id ? null : c.id)} onUpdate={(p) => update(c.id, p)} />
            ))}
          </div>
        </>
      )}
      {sel.size > 0 && (
        <div className="fixed bottom-4 left-1/2 z-30 flex -translate-x-1/2 items-center gap-1.5 rounded-xl border border-line2 bg-[#141417] p-2 shadow-2xl">
          <span className="px-2 text-[13px] font-medium tabular">{sel.size} selected</span>
          <Button size="sm" onClick={() => bulk("approve", { ids: selIds })}><Check className="h-3.5 w-3.5" />Approve</Button>
          <Button size="sm" onClick={() => bulk("reject", { ids: selIds })}><X className="h-3.5 w-3.5" />Reject</Button>
          <Button size="sm" variant="ghost" onClick={() => bulk("reset", { ids: selIds })}>Reset</Button>
          <Button size="sm" variant="ghost" onClick={clear}>Clear</Button>
        </div>
      )}
    </div>
  );
}

function TimeField({ value, onCommit, label }: { value: number; onCommit: (v: number) => void; label: string }) {
  const [txt, setTxt] = useState(fmtTime(value, 1));
  useEffect(() => setTxt(fmtTime(value, 1)), [value]);
  const commit = () => { const n = parseTime(txt); if (isNaN(n)) setTxt(fmtTime(value, 1)); else if (Math.abs(n - value) > 0.001) onCommit(n); };
  return <input aria-label={label} value={txt} onChange={(e) => setTxt(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    className="h-7 w-[72px] rounded border border-line2 bg-[#0e0e10] px-1.5 text-center text-xs tabular focus:border-accent-dim focus:outline-none" />;
}

function Row({ c, video, focused, selected, expanded, onFocus, onSelect, onToggle, onUpdate }: {
  c: Candidate; video?: Video; focused: boolean; selected: boolean; expanded: boolean; onFocus: () => void; onSelect: (s: boolean) => void; onToggle: () => void; onUpdate: (p: Parameters<typeof api.patchCandidate>[1]) => void;
}) {
  const [title, setTitle] = useState(c.title);
  useEffect(() => setTitle(c.title), [c.title]);
  const locked = c.status === "generated";
  const dur = c.end - c.start;
  const nudge = (k: "start" | "end", d: number) => onUpdate({ [k]: Math.max(0, +(c[k] + d).toFixed(2)) });
  return (
    <div id={`cand-${c.id}`} onClick={onFocus} className={cn("rounded-lg border bg-panel", focused ? "border-[#3a3a42]" : "border-line", selected && "border-accent", c.status === "rejected" && "opacity-55")}>
      <div className="flex items-center gap-3 px-3 py-2.5">
        <Checkbox checked={selected} onChange={(_, shift) => onSelect(shift)} />
        <button onClick={onToggle} className="text-muted hover:text-fg" aria-label={expanded ? "Collapse" : "Expand"}>{expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</button>
        <div className="flex w-12 shrink-0 flex-col items-center gap-1"><ScoreBadge score={c.score} />{c.recommended && <Star className="h-3 w-3 text-accent" fill="currentColor" aria-label="Recommended" />}</div>
        <div className="min-w-0 flex-1">
          <input value={title} disabled={locked} onChange={(e) => setTitle(e.target.value)} onBlur={() => title !== c.title && onUpdate({ title })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            className="w-full truncate rounded bg-transparent px-1 py-0.5 text-[13px] font-medium hover:bg-[#17171a] focus:bg-[#17171a] focus:outline-none" aria-label="Title" />
          <div className="mt-0.5 line-clamp-1 px-1 text-xs text-muted">{c.transcript_text}</div>
        </div>
        <Select className="h-7 w-28 text-xs" value={c.category} disabled={locked} onChange={(e) => onUpdate({ category: e.target.value })} aria-label="Category">{CATEGORIES.map((x) => <option key={x}>{x}</option>)}</Select>
        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
          <button className="rounded px-1 text-xs text-muted hover:bg-panel2 hover:text-fg disabled:opacity-30" disabled={locked} onClick={() => nudge("start", -0.5)} title="Start −0.5s">‹</button>
          <TimeField label="Start" value={c.start} onCommit={(v) => onUpdate({ start: v })} />
          <button className="rounded px-1 text-xs text-muted hover:bg-panel2 hover:text-fg disabled:opacity-30" disabled={locked} onClick={() => nudge("start", 0.5)} title="Start +0.5s">›</button>
          <span className="text-muted">–</span>
          <button className="rounded px-1 text-xs text-muted hover:bg-panel2 hover:text-fg disabled:opacity-30" disabled={locked} onClick={() => nudge("end", -0.5)} title="End −0.5s">‹</button>
          <TimeField label="End" value={c.end} onCommit={(v) => onUpdate({ end: v })} />
          <button className="rounded px-1 text-xs text-muted hover:bg-panel2 hover:text-fg disabled:opacity-30" disabled={locked} onClick={() => nudge("end", 0.5)} title="End +0.5s">›</button>
          <span className="w-12 text-right text-xs text-muted tabular">{dur.toFixed(1)}s</span>
        </div>
        {locked ? <Badge tone="info">Generated</Badge> : (
          <div className="flex gap-1">
            <Button size="icon" variant={c.status === "approved" ? "primary" : "secondary"} aria-label="Approve" aria-pressed={c.status === "approved"} onClick={() => onUpdate({ status: c.status === "approved" ? "pending" : "approved" })}><Check className="h-4 w-4" /></Button>
            <Button size="icon" variant={c.status === "rejected" ? "danger" : "secondary"} aria-label="Reject" aria-pressed={c.status === "rejected"} onClick={() => onUpdate({ status: c.status === "rejected" ? "pending" : "rejected" })}><X className="h-4 w-4" /></Button>
          </div>
        )}
      </div>
      {expanded && (
        <div className="grid grid-cols-5 gap-4 border-t border-line px-4 py-3">
          <div className="col-span-2">{video?.proxy_url ? <Player src={url(video.proxy_url)} start={c.start} end={c.end} /> : <div className="text-xs text-muted">Preview not available yet.</div>}</div>
          <div className="col-span-3 space-y-3">
            <p className="text-[13px] leading-relaxed text-[#cfcfd4]">{c.transcript_text}</p>
            {c.rationale && <p className="text-xs text-muted"><b className="text-fg">Why: </b>{c.rationale}</p>}
            <Breakdown c={c} />
          </div>
        </div>
      )}
    </div>
  );
}

function Player({ src, start, end }: { src: string; start: number; end: number }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  useEffect(() => { if (ref.current) ref.current.currentTime = start; }, [start, src]);
  return (
    <div>
      <video ref={ref} src={src} preload="metadata" className="w-full rounded-md" onLoadedMetadata={(e) => { e.currentTarget.currentTime = start; }}
        onTimeUpdate={(e) => { const v = e.currentTarget; if (v.currentTime >= end) { v.pause(); v.currentTime = start; } }}
        onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} controls />
      <div className="mt-1.5 flex items-center gap-2 text-xs text-muted">
        <Button size="sm" onClick={() => { const v = ref.current!; if (v.paused) { if (v.currentTime < start || v.currentTime >= end) v.currentTime = start; void v.play(); } else v.pause(); }}><Play className="h-3 w-3" />{playing ? "Pause" : "Play this moment"}</Button>
        <span className="tabular">{fmtTime(start, 1)} → {fmtTime(end, 1)}</span>
      </div>
    </div>
  );
}

function Breakdown({ c }: { c: Candidate }) {
  const b = c.score_breakdown;
  if (!b?.dimensions) return null;
  const pen = Object.entries(b.penalties ?? {});
  return (
    <div className="rounded-md border border-line bg-[#0e0e10] p-3">
      <div className="mb-2 flex items-center justify-between text-xs"><span className="font-medium">Score breakdown</span><span className="text-muted">Internal prioritisation score — not a performance prediction · {c.provider}</span></div>
      <div className="space-y-1.5">
        {Object.entries(b.dimensions).map(([k, v]) => (
          <div key={k} className="grid grid-cols-[170px_1fr_70px] items-center gap-2 text-xs">
            <span className="text-muted">{DIM_LABEL[k] ?? k}</span>
            <div className="h-1.5 rounded bg-[#202024]"><div className="h-full rounded bg-accent/80" style={{ width: `${v}%` }} /></div>
            <span className="text-right tabular">{v.toFixed(0)} <span className="text-muted">×{Math.round((b.weights?.[k] ?? 0) * 100)}%</span></span>
          </div>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-line pt-2 text-xs text-muted">
        <span>Weighted base {b.base?.toFixed(1)}</span>
        {pen.length ? pen.map(([k, v]) => <Badge key={k} tone="warn">−{v} {k.replace(/_/g, " ")}</Badge>) : <span>· no penalties</span>}
        {b.edited_bounds && <Badge tone="info">trimmed by you — score is from the original range</Badge>}
        <span className="ml-auto text-sm font-medium text-fg">{c.score.toFixed(1)}</span>
      </div>
    </div>
  );
}
