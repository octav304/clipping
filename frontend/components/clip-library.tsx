"use client";
import { Check, CheckCheck, Download, RefreshCw, SlidersHorizontal, Trash2, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { api, type Clip } from "@/lib/api";
import { useQuery, useSelection } from "@/lib/hooks";
import { ClipCard, PreviewModal } from "./clip-card";
import { ExportDialog } from "./export-dialog";
import { Button, Card, Empty, ErrorBox, Field, Input, Loading, Modal, Select, Textarea, useAction } from "./ui";

export const CATEGORIES = ["story", "advice", "humor", "opinion", "fact", "emotional", "question", "conclusion", "other"];

export function ClipLibrary({ campaignId }: { campaignId?: number }) {
  const sp = useSearchParams();
  const [f, setF] = useState({
    campaign: campaignId ? String(campaignId) : sp.get("campaign") ?? "", approval: sp.get("approval") ?? "", status: "", exported: "", category: "",
    minScore: "", minDur: "", maxDur: "", q: "", sort: "number",
  });
  const set = (k: keyof typeof f, v: string) => setF((p) => ({ ...p, [k]: v }));
  const campaigns = useQuery(["campaigns"], () => api.campaigns(), { enabled: !campaignId });
  const params = useMemo(() => ({
    campaign_id: campaignId ?? (f.campaign || undefined), approval: f.approval || undefined, status: f.status || undefined,
    export_status: f.exported || undefined, category: f.category || undefined, min_score: f.minScore || undefined,
    min_duration: f.minDur || undefined, max_duration: f.maxDur || undefined, q: f.q || undefined, sort: f.sort,
  }), [f, campaignId]);
  const q = useQuery(["clips", params], () => api.clips(params), { interval: (d) => (d?.some((c) => c.status === "queued" || c.status === "rendering") ? 1500 : 8000) });
  const clips = q.data ?? [];
  const order = useMemo(() => clips.map((c) => c.id), [clips]);
  const { sel, toggle, clear, setAll } = useSelection(order);
  const [preview, setPreview] = useState<Clip | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [postOpen, setPostOpen] = useState(false);
  const [presetId, setPresetId] = useState("");
  const presets = useQuery(["presets"], () => api.presets());
  const { run, busy } = useAction();
  useEffect(() => { try { sessionStorage.setItem("cf-clip-order", JSON.stringify(order)); } catch { /* ignore */ } }, [order]);

  const ids = [...sel];
  const selClips = clips.filter((c) => sel.has(c.id));
  const bulk = (action: string, extra: Record<string, unknown> = {}, ok?: string) =>
    run(async () => { const r = await api.bulkClips({ ids, action, ...extra }); await q.refetch(); return r; }, ok);

  return (
    <div className="pb-20">
      <Card className="mb-4 grid grid-cols-6 gap-2.5 p-3 xl:grid-cols-12">
        {!campaignId && <Field label="Campaign" className="col-span-2"><Select value={f.campaign} onChange={(e) => set("campaign", e.target.value)}><option value="">All campaigns</option>{campaigns.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>}
        <Field label="Approval" className="col-span-2"><Select value={f.approval} onChange={(e) => set("approval", e.target.value)}><option value="">Any</option><option value="pending">Pending review</option><option value="approved">Approved</option><option value="rejected">Rejected</option></Select></Field>
        <Field label="Processing" className="col-span-2"><Select value={f.status} onChange={(e) => set("status", e.target.value)}><option value="">Any</option><option value="ready">Ready</option><option value="queued,rendering">In progress</option><option value="failed">Failed</option></Select></Field>
        <Field label="Export" className="col-span-2"><Select value={f.exported} onChange={(e) => set("exported", e.target.value)}><option value="">Any</option><option value="exported">Exported</option><option value="none">Not exported</option></Select></Field>
        <Field label="Category" className="col-span-2"><Select value={f.category} onChange={(e) => set("category", e.target.value)}><option value="">Any</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</Select></Field>
        <Field label="Min score" className="col-span-1"><Input type="number" min={0} max={100} value={f.minScore} onChange={(e) => set("minScore", e.target.value)} placeholder="0" /></Field>
        <Field label="Min length (s)" className="col-span-1"><Input type="number" value={f.minDur} onChange={(e) => set("minDur", e.target.value)} /></Field>
        <Field label="Max length (s)" className="col-span-1"><Input type="number" value={f.maxDur} onChange={(e) => set("maxDur", e.target.value)} /></Field>
        <Field label="Search" className="col-span-2"><Input value={f.q} onChange={(e) => set("q", e.target.value)} placeholder="Title…" /></Field>
        <Field label="Sort" className="col-span-2"><Select value={f.sort} onChange={(e) => set("sort", e.target.value)}><option value="number">Clip number</option><option value="score">Score</option><option value="newest">Newest</option><option value="duration">Duration</option></Select></Field>
      </Card>

      {q.loading && !q.data ? <Loading /> : q.error && !q.data ? <ErrorBox message={q.error} onRetry={q.refetch} /> :
        clips.length === 0 ? <Empty title="No clips match" body={Object.values(f).some((v) => v && v !== "number") ? "Try clearing some filters." : "Approve moments in a campaign and generate clips — they appear here."} /> : (
          <>
            <div className="mb-2 flex items-center justify-between text-xs text-muted">
              <span>{clips.length} clip(s)</span>
              <button className="hover:text-fg" onClick={() => (sel.size === clips.length ? clear() : setAll(order))}>{sel.size === clips.length ? "Clear selection" : "Select all in view"}</button>
            </div>
            <div className="grid grid-cols-3 gap-3 lg:grid-cols-4 xl:grid-cols-6 2xl:grid-cols-7">
              {clips.map((c) => <ClipCard key={c.id} clip={c} selected={sel.has(c.id)} onSelect={(shift) => toggle(c.id, shift)} onPreview={() => setPreview(c)} showCampaign={!campaignId} />)}
            </div>
          </>
        )}

      {sel.size > 0 && (
        <div className="fixed bottom-4 left-1/2 z-30 flex max-w-[calc(100vw-280px)] -translate-x-1/2 flex-wrap items-center gap-1.5 rounded-xl border border-line2 bg-[#141417] p-2 shadow-2xl">
          <span className="px-2 text-[13px] font-medium tabular">{sel.size} selected</span>
          <Button size="sm" onClick={() => bulk("approve", {}, "Approved")} disabled={busy}><Check className="h-3.5 w-3.5" />Approve</Button>
          <Button size="sm" onClick={() => bulk("reject", {}, "Rejected")} disabled={busy}><X className="h-3.5 w-3.5" />Reject</Button>
          <Button size="sm" variant="ghost" onClick={() => bulk("reset")} disabled={busy}>Reset</Button>
          <span className="mx-1 h-5 w-px bg-line2" />
          <Select className="h-7 w-32 text-xs" value={presetId} onChange={(e) => setPresetId(e.target.value)}><option value="">Preset…</option>{presets.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
          <Button size="sm" disabled={!presetId || busy} onClick={() => bulk("apply_preset", { preset_id: Number(presetId) }, "Preset applied — re-rendering")}>Apply</Button>
          <Button size="sm" onClick={() => setEditOpen(true)}><SlidersHorizontal className="h-3.5 w-3.5" />Edit…</Button>
          <Button size="sm" onClick={() => setPostOpen(true)}>Post text…</Button>
          <Button size="sm" onClick={() => bulk("rerender", {}, "Re-render queued (unchanged clips are skipped)")} disabled={busy}><RefreshCw className="h-3.5 w-3.5" />Re-render</Button>
          <span className="mx-1 h-5 w-px bg-line2" />
          <Button size="sm" variant="primary" onClick={() => setExportOpen(true)}><Download className="h-3.5 w-3.5" />Export</Button>
          <Button size="sm" variant="danger" onClick={() => { if (confirm(`Delete ${sel.size} clip(s)? Rendered files are removed.`)) bulk("delete", {}, "Deleted").then(clear); }}><Trash2 className="h-3.5 w-3.5" /></Button>
          <Button size="sm" variant="ghost" onClick={clear}>Clear</Button>
        </div>
      )}

      <PreviewModal clip={preview} onClose={() => setPreview(null)} />
      <ExportDialog open={exportOpen} onOpenChange={setExportOpen} target={{ clip_ids: ids }} clips={selClips} onDone={q.refetch} />
      <BulkEditDialog open={editOpen} onOpenChange={setEditOpen} count={sel.size} clips={clips} selectedIds={ids} campaignId={campaignId ?? (f.campaign ? Number(f.campaign) : undefined)} onDone={() => q.refetch()} />
      <PostTextDialog open={postOpen} onOpenChange={setPostOpen} count={sel.size} onSave={(t) => bulk("set_post_text", { post_text: t }, "Post text updated").then(() => setPostOpen(false))} />
    </div>
  );
}

function PostTextDialog({ open, onOpenChange, count, onSave }: { open: boolean; onOpenChange: (o: boolean) => void; count: number; onSave: (t: string) => void }) {
  const [t, setT] = useState("");
  return (
    <Modal open={open} onOpenChange={onOpenChange} title={`Set post text for ${count} clip(s)`} description="Used by the compliance check for required hashtags and mentions. Replaces each clip's current post text."
      footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" onClick={() => onSave(t)}>Apply</Button></>}>
      <Textarea value={t} onChange={(e) => setT(e.target.value)} className="min-h-[120px]" placeholder="Caption text with #hashtags and @mentions" />
    </Modal>
  );
}

const NC = "";
function BulkEditDialog({ open, onOpenChange, count, clips, selectedIds, campaignId, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; count: number; clips: Clip[]; selectedIds: number[]; campaignId?: number; onDone: () => void }) {
  const [v, setV] = useState({ preset: NC, caps: NC, anim: NC, title: NC, layout: NC, zoom: NC, norm: NC, denoise: NC, silence: NC, fillers: NC });
  const [scope, setScope] = useState<"selected" | "campaign" | "video">("selected");
  const [video, setVideo] = useState("");
  const { run, busy } = useAction();
  const sources = useMemo(() => [...new Map(clips.map((c) => [c.video_id, c.source_name])).entries()], [clips]);
  const yn = (s: string) => s === "on";
  const build = () => {
    const p: Record<string, Record<string, unknown>> = {};
    const put = (g: string, k: string, val: unknown) => { (p[g] ??= {})[k] = val; };
    if (v.preset) put("captions", "preset", v.preset);
    if (v.caps) put("captions", "enabled", yn(v.caps));
    if (v.anim) put("captions", "animation", v.anim);
    if (v.title) put("title", "enabled", yn(v.title));
    if (v.layout) put("layout", "mode", v.layout);
    if (v.zoom) put("layout", "zoom", Number(v.zoom));
    if (v.norm) put("audio", "normalize", yn(v.norm));
    if (v.denoise) put("audio", "denoise", yn(v.denoise));
    if (v.silence) put("audio", "remove_silence", yn(v.silence));
    if (v.fillers) put("audio", "remove_fillers", yn(v.fillers));
    return p;
  };
  const patch = build();
  const empty = Object.keys(patch).length === 0;
  const apply = async () => {
    const scopeArgs = scope === "selected" ? { ids: selectedIds } : scope === "campaign" ? { campaign_id: campaignId } : { video_id: Number(video) };
    const r = await run(() => api.bulkClips({ ...scopeArgs, action: "update_settings", settings: patch }));
    if (r) { onDone(); onOpenChange(false); }
  };
  const onOff = (k: keyof typeof v, label: string) => (
    <Field label={label}><Select value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })}><option value={NC}>No change</option><option value="on">On</option><option value="off">Off</option></Select></Field>
  );
  return (
    <Modal open={open} onOpenChange={onOpenChange} wide title="Edit settings in bulk" description="Only fields you change are applied. Affected clips are re-rendered; clips whose result wouldn't change are skipped."
      footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" loading={busy} disabled={empty || (scope === "video" && !video) || (scope === "campaign" && !campaignId)} onClick={apply}>Apply &amp; re-render</Button></>}>
      <div className="space-y-4">
        <Field label="Apply to"><Select value={scope} onChange={(e) => setScope(e.target.value as typeof scope)}>
          <option value="selected">The {count} selected clip(s)</option>
          <option value="campaign" disabled={!campaignId}>Every clip in the campaign{campaignId ? "" : " (pick a campaign filter first)"}</option>
          <option value="video">Every clip from one source video</option></Select></Field>
        {scope === "video" && <Field label="Source video"><Select value={video} onChange={(e) => setVideo(e.target.value)}><option value="">Choose…</option>{sources.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</Select></Field>}
        <div className="grid grid-cols-3 gap-3">
          <Field label="Caption preset"><Select value={v.preset} onChange={(e) => setV({ ...v, preset: e.target.value })}><option value={NC}>No change</option>{["clean", "bold", "podcast", "minimal", "viral"].map((x) => <option key={x}>{x}</option>)}</Select></Field>
          {onOff("caps", "Captions")}
          <Field label="Caption animation"><Select value={v.anim} onChange={(e) => setV({ ...v, anim: e.target.value })}><option value={NC}>No change</option><option value="none">None</option><option value="word">Word-by-word</option><option value="pop">Pop</option></Select></Field>
          {onOff("title", "Title overlay")}
          <Field label="Layout"><Select value={v.layout} onChange={(e) => setV({ ...v, layout: e.target.value })}><option value={NC}>No change</option><option value="auto">Auto</option><option value="fill">Fill</option><option value="blur">Blurred background</option><option value="split">Split screen</option></Select></Field>
          <Field label="Slow zoom"><Select value={v.zoom} onChange={(e) => setV({ ...v, zoom: e.target.value })}><option value={NC}>No change</option><option value="0">Off</option><option value="0.04">Subtle</option><option value="0.08">Medium</option></Select></Field>
          {onOff("norm", "Normalise audio")}{onOff("denoise", "Noise reduction")}{onOff("silence", "Shorten long pauses")}{onOff("fillers", "Remove filler words")}
        </div>
      </div>
    </Modal>
  );
}
