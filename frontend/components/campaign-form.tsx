"use client";
import { useEffect, useState } from "react";
import { api, type Campaign, type CampaignInput } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { Button, Field, Input, Modal, NumberInput, Select, TagInput, Textarea, useAction } from "./ui";

const BLANK: CampaignInput = {
  name: "", creator: "", description: "", requirements: "", hashtags: [], mentions: [], min_duration: 20, max_duration: 60,
  preferred_duration: 40, aspect_ratio: "9:16", target_clips: 20, preset_id: null, allowed_source: "", status: "active",
};

export function CampaignForm({ open, onOpenChange, campaign, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; campaign?: Campaign | null; onSaved: (c: Campaign) => void }) {
  const [f, setF] = useState<CampaignInput>(BLANK);
  const presets = useQuery(["presets"], () => api.presets());
  const { run, busy } = useAction();
  useEffect(() => {
    if (!open) return;
    if (campaign) { const { id, created_at, updated_at, video_count, clip_count, approved_count, exported_count, pending_count, ...rest } = campaign; void id; void created_at; void updated_at; void video_count; void clip_count; void approved_count; void exported_count; void pending_count; setF(rest); }
    else setF(BLANK);
  }, [open, campaign]);
  const set = <K extends keyof CampaignInput>(k: K, v: CampaignInput[K]) => setF((p) => ({ ...p, [k]: v }));
  const err = !f.name.trim() ? "Give the campaign a name." : f.min_duration > f.max_duration ? "Minimum duration cannot exceed the maximum." :
    f.preferred_duration < f.min_duration || f.preferred_duration > f.max_duration ? "Preferred duration must be between the minimum and maximum." : null;
  const save = async () => {
    const saved = await run(() => (campaign ? api.updateCampaign(campaign.id, f) : api.createCampaign(f)), campaign ? "Campaign saved" : "Campaign created");
    if (saved) { onSaved(saved); onOpenChange(false); }
  };
  return (
    <Modal open={open} onOpenChange={onOpenChange} wide title={campaign ? "Edit campaign" : "New campaign"} description="Campaigns are independent: sources, clips and exports never mix."
      footer={<><span className="mr-auto self-center text-xs text-danger">{err}</span><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" disabled={!!err} loading={busy} onClick={save}>{campaign ? "Save changes" : "Create campaign"}</Button></>}>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3.5">
        <Field label="Campaign name"><Input value={f.name} onChange={(e) => set("name", e.target.value)} autoFocus placeholder="e.g. Podcast highlights – March" /></Field>
        <Field label="Creator / brand"><Input value={f.creator} onChange={(e) => set("creator", e.target.value)} placeholder="Used in exported filenames" /></Field>
        <Field label="Description" className="col-span-2"><Textarea value={f.description} onChange={(e) => set("description", e.target.value)} /></Field>
        <Field label="Campaign requirements" hint="One per line. These become a manual checklist — the app can't verify free text on its own." className="col-span-2">
          <Textarea value={f.requirements} onChange={(e) => set("requirements", e.target.value)} placeholder={"No copyrighted music\nShow the creator's face in the first 3 seconds"} /></Field>
        <Field label="Required hashtags"><TagInput prefix="#" value={f.hashtags} onChange={(v) => set("hashtags", v)} placeholder="#fyp  (Enter to add)" /></Field>
        <Field label="Required mentions"><TagInput prefix="@" value={f.mentions} onChange={(v) => set("mentions", v)} placeholder="@creator" /></Field>
        <div className="col-span-2 grid grid-cols-4 gap-3">
          <Field label="Min duration (s)"><NumberInput value={f.min_duration} onChange={(v) => set("min_duration", v)} min={1} max={600} /></Field>
          <Field label="Preferred (s)"><NumberInput value={f.preferred_duration} onChange={(v) => set("preferred_duration", v)} min={1} max={900} /></Field>
          <Field label="Max duration (s)"><NumberInput value={f.max_duration} onChange={(v) => set("max_duration", v)} min={1} max={900} /></Field>
          <Field label="Target clips"><NumberInput value={f.target_clips} onChange={(v) => set("target_clips", Math.round(v))} min={1} max={500} /></Field>
        </div>
        <Field label="Aspect ratio"><Select value={f.aspect_ratio} onChange={(e) => set("aspect_ratio", e.target.value as CampaignInput["aspect_ratio"])}>
          {["9:16", "1:1", "4:5", "16:9"].map((a) => <option key={a}>{a}</option>)}</Select></Field>
        <Field label="Editing preset"><Select value={f.preset_id ?? ""} onChange={(e) => set("preset_id", e.target.value ? Number(e.target.value) : null)}>
          <option value="">Basic (default)</option>{presets.data?.map((p) => <option key={p.id} value={p.id}>{p.name}{p.builtin ? "" : " (custom)"}</option>)}</Select></Field>
        <Field label="Allowed source material" hint="What the campaign permits. You'll be asked to confirm each source video against this." className="col-span-2">
          <Input value={f.allowed_source} onChange={(e) => set("allowed_source", e.target.value)} placeholder="e.g. Official podcast episodes only" /></Field>
        <Field label="Status"><Select value={f.status} onChange={(e) => set("status", e.target.value)}>
          {["draft", "active", "paused", "completed", "archived"].map((s) => <option key={s}>{s}</option>)}</Select></Field>
      </div>
    </Modal>
  );
}
