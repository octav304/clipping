"use client";
import { ArrowLeft, Check, ChevronLeft, ChevronRight, Copy, HelpCircle, Play, RefreshCw, Save, Scissors, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CaptionWords } from "@/components/editor/caption-words";
import { CropPicker } from "@/components/editor/crop-picker";
import { TrimBar } from "@/components/editor/trim-bar";
import { QcPanel } from "@/components/qc-panel";
import { AudioPanel, BrandingPanel, CaptionsPanel, LayoutPanel, MusicPanel, TitlePanel } from "@/components/settings-form";
import { ApprovalBadge, ClipStatusBadge, ComplianceBadge, WarnLine } from "@/components/status";
import { Badge, Button, Card, Checkbox, ErrorBox, Field, Input, Kbd, Loading, Modal, NumberInput, Progress, Select, Tabs, Textarea, useAction, useToast } from "@/components/ui";
import { CATEGORIES } from "@/components/clip-library";
import { api, url, type Clip, type DeepPartial, type EditSettings, type Word } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { clamp, deepMerge, fmtTime } from "@/lib/utils";

type Tab = "trim" | "captions" | "layout" | "audio" | "music" | "branding" | "title" | "preset" | "post";

/** Leaf-level diff: what changed between server settings and the draft. */
function diff(a: unknown, b: unknown): unknown {
  if (typeof b !== "object" || b === null || Array.isArray(b) || typeof a !== "object" || a === null) return JSON.stringify(a) === JSON.stringify(b) ? undefined : b;
  const out: Record<string, unknown> = {};
  for (const k of Object.keys(b as object)) { const d = diff((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]); if (d !== undefined) out[k] = d; }
  return Object.keys(out).length ? out : undefined;
}

const SHORTCUTS: [string, string][] = [["Space", "Play / pause"], ["J / K", "Previous / next clip"], ["A", "Approve"], ["R", "Reject"], ["[  ]", "Nudge start −/+ 0.5s"], ["{  }", "Nudge end −/+ 0.5s"], ["Ctrl+S", "Save"], ["Ctrl+Enter", "Save & re-render"], ["?", "This help"]];

function Editor({ id }: { id: number }) {
  const router = useRouter();
  const { push } = useToast();
  const clipQ = useQuery(["clip", id], () => api.clip(id), { interval: (d) => (d && (d.status === "queued" || d.status === "rendering") ? 1200 : 6000) });
  const clip = clipQ.data;
  const videoQ = useQuery(["video", clip?.video_id], () => api.video(clip!.video_id), { enabled: !!clip });
  const presets = useQuery(["presets"], () => api.presets());
  const wordsQ = useQuery(["capwords", id, clip?.updated_at && clip.caption_words === null], () => api.captionWords(id), { enabled: !!clip });
  const { run, busy } = useAction();

  const [draft, setDraft] = useState<EditSettings | null>(null);
  const [meta, setMeta] = useState({ title: "", category: "other", start: 0, end: 1, post: "" });
  const [words, setWords] = useState<Word[] | null>(null); // null = untouched
  const [tab, setTab] = useState<Tab>("trim");
  const [mode, setMode] = useState<"rendered" | "source">("rendered");
  const [help, setHelp] = useState(false);
  const [playhead, setPlayhead] = useState(0);
  const [initFor, setInitFor] = useState<number | null>(null);
  const [presetPick, setPresetPick] = useState("");
  const [newPreset, setNewPreset] = useState("");
  const [scope, setScope] = useState<"video" | "campaign">("video");
  const srcRef = useRef<HTMLVideoElement>(null);
  const outRef = useRef<HTMLVideoElement>(null);

  const reset = useCallback((c: Clip) => {
    setDraft(structuredClone(c.settings)); setMeta({ title: c.title, category: c.category, start: c.start, end: c.end, post: c.post_text }); setWords(null);
  }, []);
  useEffect(() => { if (clip && initFor !== clip.id) { reset(clip); setInitFor(clip.id); setMode(clip.video_url ? "rendered" : "source"); } }, [clip, initFor, reset]);

  const dirty = useMemo(() => {
    if (!clip || !draft) return false;
    return !!diff(clip.settings, draft) || meta.title !== clip.title || meta.category !== clip.category || meta.start !== clip.start || meta.end !== clip.end || meta.post !== clip.post_text || words !== null;
  }, [clip, draft, meta, words]);

  const setS = useCallback((p: DeepPartial<EditSettings>) => setDraft((d) => (d ? deepMerge(d, p) : d)), []);
  const baseWords = wordsQ.data?.words ?? [];
  const curWords = words ?? baseWords;

  const buildPatch = () => {
    const body: Record<string, unknown> = {};
    if (!clip || !draft) return body;
    const sd = diff(clip.settings, draft); if (sd) body.settings = sd;
    if (meta.title !== clip.title) body.title = meta.title;
    if (meta.category !== clip.category) body.category = meta.category;
    if (meta.start !== clip.start) body.start = meta.start;
    if (meta.end !== clip.end) body.end = meta.end;
    if (meta.post !== clip.post_text) body.post_text = meta.post;
    if (words !== null) body.caption_words = words;
    return body;
  };
  const save = async (rerender: boolean) => {
    if (!clip) return;
    const body = buildPatch();
    const r = await run(async () => {
      let c = clip;
      if (Object.keys(body).length) c = await api.patchClip(id, body);
      if (rerender) c = await api.renderClip(id);
      return c;
    }, rerender ? "Saved — re-rendering…" : "Saved");
    if (r) { clipQ.setData(r); reset(r); wordsQ.refetch(); if (rerender) setMode("rendered"); }
  };
  const setApproval = async (a: Clip["approval"]) => { const r = await run(() => api.patchClip(id, { approval: a })); if (r) clipQ.setData(r); };

  // prev / next in the order the library last showed
  const order: number[] = useMemo(() => { try { return JSON.parse(sessionStorage.getItem("cf-clip-order") ?? "[]"); } catch { return []; } }, []);
  const idx = order.indexOf(id);
  const go = useCallback((d: number) => { const n = order[idx + d]; if (n) router.push(`/clip/?id=${n}`); }, [order, idx, router]);

  const nudge = (k: "start" | "end", d: number) => setMeta((m) => ({ ...m, [k]: clamp(+(m[k] + d).toFixed(2), 0, videoQ.data?.duration ?? 1e9) }));
  const togglePlay = () => { const v = mode === "rendered" ? outRef.current : srcRef.current; if (!v) return; if (v.paused) { if (mode === "source" && (v.currentTime < meta.start || v.currentTime >= meta.end)) v.currentTime = meta.start; void v.play(); } else v.pause(); };

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing = t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT";
      if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); void save(false); return; }
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); void save(true); return; }
      if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
      switch (e.key) {
        case " ": e.preventDefault(); togglePlay(); break;
        case "j": go(-1); break; case "k": go(1); break;
        case "a": void setApproval("approved"); break; case "r": void setApproval("rejected"); break;
        case "[": nudge("start", -0.5); break; case "]": nudge("start", 0.5); break;
        case "{": nudge("end", -0.5); break; case "}": nudge("end", 0.5); break;
        case "?": setHelp(true); break;
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  if (clipQ.loading && !clip) return <Loading />;
  if (!clip || !draft) return <ErrorBox message={clipQ.error ?? "Clip not found."} onRetry={clipQ.refetch} />;
  const v = videoQ.data;
  const working = clip.status === "queued" || clip.status === "rendering";
  const settingsPatch = diff(clip.settings, draft) as DeepPartial<EditSettings> | undefined;
  const applyToMany = async () => {
    if (!settingsPatch) { push("No unsaved settings changes to apply.", "info"); return; }
    const target = scope === "video" ? { video_id: clip.video_id } : { campaign_id: clip.campaign_id };
    const r = await run(() => api.bulkClips({ ...target, action: "update_settings", settings: settingsPatch }));
    if (r) push(`Applied to ${r.updated} clips — re-rendering those that change.`, "success");
  };
  const trimDirty = meta.start !== clip.start || meta.end !== clip.end;
  const splitHere = async () => {
    if (dirty && !confirm("You have unsaved changes to this clip's settings. Splitting uses the saved version. Continue?")) return;
    if (!(playhead > clip.start && playhead < clip.end)) { push("Move the playhead inside the clip first (Source monitor).", "error"); return; }
    const r = await run(() => api.splitClip(id, +playhead.toFixed(2)), "Split into two clips — both are re-rendering");
    if (r) { clipQ.setData(r[0]); reset(r[0]); push(`The second part is clip #${String(r[1].number).padStart(3, "0")}.`, "info"); }
  };
  const duplicate = async () => {
    const r = await run(() => api.duplicateClip(id, {}), "Variant created — rendering");
    if (r) router.push(`/clip/?id=${r.id}`);
  };
  const tabs: { id: Tab; label: string }[] = [{ id: "trim", label: "Trim" }, { id: "captions", label: "Captions" }, { id: "layout", label: "Crop & layout" }, { id: "audio", label: "Audio" }, { id: "music", label: "Music" }, { id: "branding", label: "Branding" }, { id: "title", label: "Title" }, { id: "preset", label: "Preset" }, { id: "post", label: "Post & compliance" }];

  return (
    <div>
      <div className="mb-4 flex items-center gap-3">
        <Link href={`/campaign/?id=${clip.campaign_id}`} className="text-muted hover:text-fg" aria-label="Back to campaign"><ArrowLeft className="h-4 w-4" /></Link>
        <Input value={meta.title} onChange={(e) => setMeta({ ...meta, title: e.target.value })} className="h-9 max-w-xl text-[15px] font-medium" aria-label="Clip title" />
        <span className="text-xs text-muted">#{String(clip.number).padStart(3, "0")} · {clip.campaign_name}</span>
        <div className="ml-auto flex items-center gap-1.5">
          {order.length > 1 && <><Button size="icon" variant="ghost" disabled={idx <= 0} onClick={() => go(-1)} aria-label="Previous clip"><ChevronLeft className="h-4 w-4" /></Button>
            <span className="text-xs text-muted tabular">{idx + 1}/{order.length}</span>
            <Button size="icon" variant="ghost" disabled={idx < 0 || idx >= order.length - 1} onClick={() => go(1)} aria-label="Next clip"><ChevronRight className="h-4 w-4" /></Button></>}
          <Button size="icon" variant="ghost" onClick={() => setHelp(true)} aria-label="Keyboard shortcuts"><HelpCircle className="h-4 w-4" /></Button>
          <Button variant={clip.approval === "approved" ? "primary" : "secondary"} onClick={() => setApproval(clip.approval === "approved" ? "pending" : "approved")}><Check className="h-4 w-4" />Approve</Button>
          <Button variant={clip.approval === "rejected" ? "danger" : "secondary"} onClick={() => setApproval(clip.approval === "rejected" ? "pending" : "rejected")}><X className="h-4 w-4" />Reject</Button>
          <span className="mx-1 h-5 w-px bg-line2" />
          <Button disabled={!dirty} loading={busy} onClick={() => save(false)}><Save className="h-4 w-4" />Save</Button>
          <Button variant="primary" loading={busy} disabled={!dirty && !clip.needs_render && clip.status === "ready"} onClick={() => save(true)}><RefreshCw className="h-4 w-4" />Save &amp; re-render</Button>
        </div>
      </div>

      <div className="grid grid-cols-[360px_1fr] gap-6">
        <div className="space-y-3">
          <div className="flex gap-1 rounded-md bg-panel p-0.5 text-xs">
            {(["rendered", "source"] as const).map((m) => <button key={m} onClick={() => setMode(m)} className={`flex-1 rounded px-2 py-1 ${mode === m ? "bg-panel2 text-fg" : "text-muted hover:text-fg"}`}>{m === "rendered" ? "Rendered clip" : "Source monitor"}</button>)}
          </div>
          <div className="relative overflow-hidden rounded-lg border border-line bg-black" style={{ aspectRatio: mode === "rendered" ? `${clip.out_width ?? 9}/${clip.out_height ?? 16}` : v?.width && v?.height ? `${v.width}/${v.height}` : "16/9", maxHeight: "70vh" }}>
            {mode === "rendered" ? (clip.video_url ? <video key={clip.video_url} ref={outRef} src={url(clip.video_url)} controls className="h-full w-full" />
              : <div className="flex h-full min-h-[300px] items-center justify-center p-6 text-center text-xs text-muted">{working ? "Rendering…" : clip.status === "failed" ? "The last render failed." : "Not rendered yet."}</div>)
              : v?.proxy_url ? <video ref={srcRef} src={url(v.proxy_url)} controls className="h-full w-full" onLoadedMetadata={(e) => { e.currentTarget.currentTime = meta.start; }}
                  onTimeUpdate={(e) => { const t = e.currentTarget.currentTime; setPlayhead(t); if (t >= meta.end) { e.currentTarget.pause(); e.currentTarget.currentTime = meta.start; } }} />
                : <div className="flex h-full min-h-[200px] items-center justify-center text-xs text-muted">Source preview not ready yet.</div>}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <ClipStatusBadge clip={clip} /><ApprovalBadge value={clip.approval} />{clip.status === "ready" && <ComplianceBadge c={clip.compliance} />}
            {clip.out_duration && <Badge>{fmtTime(clip.out_duration, 1)} · {clip.out_width}×{clip.out_height}</Badge>}
          </div>
          {working && <Progress value={clip.progress ?? 0} />}
          {clip.status === "failed" && clip.error && <ErrorBox message={clip.error} onRetry={() => save(true)} />}
          {clip.status === "ready" && (clip.needs_render || dirty) && <WarnLine>{dirty ? "You have unsaved changes." : "Saved changes aren't in this video yet."} Press <b>Save &amp; re-render</b> to update it. Trim changes can be previewed in the Source monitor first.</WarnLine>}
        </div>

        <Card className="min-w-0">
          <div className="px-3 pt-1"><Tabs<Tab> tabs={tabs} value={tab} onChange={setTab} /></div>
          <div className="space-y-5 p-5">
            {tab === "trim" && v?.duration && (
              <>
                <TrimBar duration={v.duration} start={meta.start} end={meta.end} playhead={playhead} onChange={(s, e) => setMeta((m) => ({ ...m, start: s, end: e }))}
                  onSeek={(t) => { setMode("source"); requestAnimationFrame(() => { if (srcRef.current) srcRef.current.currentTime = t; }); }} />
                <div className="grid grid-cols-3 gap-4">
                  <Field label="Start (s)"><div className="flex gap-1"><Button size="icon" onClick={() => nudge("start", -0.5)}>−</Button><NumberInput value={meta.start} step={0.1} min={0} onChange={(x) => setMeta({ ...meta, start: x })} /><Button size="icon" onClick={() => nudge("start", 0.5)}>+</Button></div></Field>
                  <Field label="End (s)"><div className="flex gap-1"><Button size="icon" onClick={() => nudge("end", -0.5)}>−</Button><NumberInput value={meta.end} step={0.1} min={0} onChange={(x) => setMeta({ ...meta, end: x })} /><Button size="icon" onClick={() => nudge("end", 0.5)}>+</Button></div></Field>
                  <Field label="Length"><div className="flex h-8 items-center text-[13px] tabular">{(meta.end - meta.start).toFixed(1)}s</div></Field>
                </div>
                <div className="flex items-center gap-3"><Button size="sm" onClick={() => { setMode("source"); requestAnimationFrame(() => { if (srcRef.current) { srcRef.current.currentTime = meta.start; void srcRef.current.play(); } }); }}><Play className="h-3.5 w-3.5" />Preview trimmed range</Button>
                  <Field label="Category" className="w-40"><Select value={meta.category} onChange={(e) => setMeta({ ...meta, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</Select></Field></div>
                <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
                  <Button size="sm" disabled={busy || trimDirty} onClick={splitHere} title="Cut this clip in two at the playhead of the Source monitor"><Scissors className="h-3.5 w-3.5" />Split at playhead ({fmtTime(playhead, 1)})</Button>
                  <Button size="sm" disabled={busy} onClick={duplicate} title="Make a copy of this moment to style differently"><Copy className="h-3.5 w-3.5" />Duplicate as variant</Button>
                  <span className="text-xs text-muted">{trimDirty ? "Save your trim first." : "Move the playhead in the Source monitor, then split. Each part must be ≥ 3 s."}</span>
                </div>
                {(meta.start !== clip.start || meta.end !== clip.end) && <p className="text-xs text-muted">Changing the range re-cuts the video and re-syncs captions to the transcript for the new range (unless you edited caption words).</p>}
              </>
            )}
            {tab === "captions" && (
              <>
                <CaptionsPanel s={draft} set={setS} />
                <div className="border-t border-line pt-4"><CaptionWords words={curWords} custom={words !== null || !!wordsQ.data?.custom} onChange={setWords}
                  onRegenerate={async () => { const r = await run(() => api.regenCaptions(id), "Captions regenerated from transcript"); if (r) { setWords(null); clipQ.setData(r); wordsQ.refetch(); } }} /></div>
              </>
            )}
            {tab === "layout" && (
              <>
                <LayoutPanel s={draft} set={setS} />
                {v?.proxy_url && v.width && v.height && draft.layout.mode !== "blur" && (
                  <div className="border-t border-line pt-4"><div className="mb-2 text-xs font-medium">Manual crop</div>
                    <CropPicker src={url(v.proxy_url)} at={meta.start + 1} srcW={v.width} srcH={v.height} aspect={draft.aspect} mode={draft.layout.mode} manual={draft.layout.manual} onChange={(m) => setS({ layout: { manual: m } })} /></div>
                )}
              </>
            )}
            {tab === "audio" && <AudioPanel s={draft} set={setS} />}
            {tab === "music" && <MusicPanel s={draft} set={setS} />}
            {tab === "branding" && <BrandingPanel s={draft} set={setS} />}
            {tab === "title" && <TitlePanel s={draft} set={setS} clipTitle={meta.title} />}
            {tab === "preset" && (
              <div className="space-y-5">
                <div className="flex items-end gap-2"><Field label="Apply a preset to this clip" className="w-64"><Select value={presetPick} onChange={(e) => setPresetPick(e.target.value)}><option value="">Choose…</option>{presets.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
                  <Button disabled={!presetPick} onClick={async () => { if (dirty && !confirm("Applying a preset replaces unsaved setting changes. Continue?")) return; const r = await run(() => api.bulkClips({ ids: [id], action: "apply_preset", preset_id: Number(presetPick) }), "Preset applied — re-rendering"); if (r) { const c = await api.clip(id); clipQ.setData(c); reset(c); } }}>Apply</Button></div>
                <div className="flex items-end gap-2 border-t border-line pt-4"><Field label="Save current settings as a new preset" className="w-64"><Input value={newPreset} onChange={(e) => setNewPreset(e.target.value)} placeholder="Preset name" /></Field>
                  <Button disabled={!newPreset.trim()} onClick={async () => { const { aspect, ...rest } = draft; void aspect; const r = await run(() => api.createPreset({ name: newPreset.trim(), settings: rest }), "Preset saved"); if (r) { setNewPreset(""); presets.refetch(); } }}>Save preset</Button></div>
                <div className="space-y-2 border-t border-line pt-4">
                  <div className="text-xs font-medium">Apply unsaved setting changes to more clips</div>
                  <div className="flex items-end gap-2"><Field label="Scope" className="w-72"><Select value={scope} onChange={(e) => setScope(e.target.value as typeof scope)}><option value="video">Every clip from this source video</option><option value="campaign">Every clip in this campaign</option></Select></Field>
                    <Button disabled={!settingsPatch} loading={busy} onClick={applyToMany}>Apply changes</Button></div>
                  <p className="text-xs text-muted">Only the settings you changed are sent. For “selected clips”, use the Clip library bulk bar.</p>
                </div>
              </div>
            )}
            {tab === "post" && (
              <div className="space-y-4">
                <Field label="Post text" hint="Caption you will post with this clip. Required hashtags and mentions are checked against it (after you save)."><Textarea className="min-h-[110px]" value={meta.post} onChange={(e) => setMeta({ ...meta, post: e.target.value })} /></Field>
                <CoverPicker clip={clip} getTime={() => outRef.current?.currentTime ?? null} onSet={async (t) => { const r = await run(() => api.patchClip(id, { cover_time: t }), t === null ? "Cover set to automatic" : "Cover frame saved"); if (r) clipQ.setData(r); }} />
                <QcPanel clip={clip} />
                <Compliance clip={clip} dirty={meta.post !== clip.post_text} onTick={async (cid, val) => { const r = await run(() => api.patchClip(id, { manual_checks: { [cid]: val } })); if (r) clipQ.setData(r); }} />
              </div>
            )}
          </div>
        </Card>
      </div>

      <Modal open={help} onOpenChange={setHelp} title="Keyboard shortcuts">
        <div className="space-y-2">{SHORTCUTS.map(([k, d]) => <div key={k} className="flex items-center justify-between text-[13px]"><span>{d}</span><Kbd>{k}</Kbd></div>)}</div>
      </Modal>
    </div>
  );
}

function CoverPicker({ clip, getTime, onSet }: { clip: Clip; getTime: () => number | null; onSet: (t: number | null) => void }) {
  return (
    <div className="rounded-lg border border-line bg-[#0e0e10] p-3">
      <div className="mb-1 text-[13px] font-medium">Cover image (used when you export with “cover image”)</div>
      <p className="mb-2 text-xs text-muted">{clip.cover_time === null ? "Automatic: the sharpest, best-exposed frame is picked when you export." : `Fixed at ${clip.cover_time.toFixed(1)} s into the clip.`}</p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={clip.status !== "ready"} onClick={() => { const t = getTime(); if (t === null) return; onSet(+t.toFixed(2)); }}>Use current frame of the rendered clip</Button>
        <Button size="sm" variant="ghost" disabled={clip.cover_time === null} onClick={() => onSet(null)}>Back to automatic</Button>
      </div>
      <p className="mt-2 text-[11px] text-[#6b6b73]">Pause the “Rendered clip” player on the frame you want, then press the button.</p>
    </div>
  );
}

function Compliance({ clip, dirty, onTick }: { clip: Clip; dirty: boolean; onTick: (id: string, v: boolean) => void }) {
  const c = clip.compliance;
  if (!c) return null;
  const tone = { pass: "text-accent", fail: "text-danger", pending: "text-warn", manual: "text-warn" } as const;
  const icon = { pass: "✓", fail: "✗", pending: "…", manual: "?" } as const;
  return (
    <div className="rounded-lg border border-line bg-[#0e0e10] p-3">
      <div className="mb-2 flex items-center justify-between"><span className="text-[13px] font-medium">Campaign compliance</span><ComplianceBadge c={c} /></div>
      {c.status !== "pass" && <p className="mb-2 text-xs text-warn">{c.status === "fail" ? "This clip fails at least one requirement." : "Not every requirement could be verified. This clip is NOT marked compliant."}</p>}
      {dirty && <p className="mb-2 text-xs text-muted">Hashtag/mention checks use the saved post text — save to refresh them.</p>}
      <ul className="space-y-1.5">
        {c.checks.map((k) => (
          <li key={k.id} className="flex items-start gap-2 text-[13px]">
            {k.id.startsWith("req:") || k.id === "source:allowed" ? <Checkbox checked={k.status === "pass"} onChange={(v) => onTick(k.id, v)} className="mt-0.5" /> : <span className={`mt-px w-4 text-center font-bold ${tone[k.status]}`}>{icon[k.status]}</span>}
            <div><div>{k.label}</div>{k.detail && <div className="text-xs text-muted">{k.detail}</div>}</div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<Loading />}><Wrapper /></Suspense>;
}
function Wrapper() {
  const id = Number(useSearchParams().get("id"));
  if (!id) return <ErrorBox message="No clip selected." />;
  return <Editor key={id} id={id} />;
}
