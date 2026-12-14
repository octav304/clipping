"use client";
import { Music, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { api, url, type Asset, type DeepPartial, type EditSettings, type LogoPosition } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtBytes } from "@/lib/utils";
import { Button, Field, Input, NumberInput, Progress, Select, Slider, Switch, ColorInput, useAction, useToast } from "./ui";

export type SetFn = (patch: DeepPartial<EditSettings>) => void;
interface P { s: EditSettings; set: SetFn }

export const CAPTION_PRESET_LABEL: Record<string, string> = { clean: "Clean", bold: "Bold", podcast: "Podcast", minimal: "Minimal", viral: "Viral (word-by-word)" };

export function CaptionsPanel({ s, set }: P) {
  const schema = useQuery(["schema"], () => api.schema());
  const c = s.captions;
  const setC = (p: Partial<EditSettings["captions"]>) => set({ captions: p });
  const pickPreset = (key: string) => set({ captions: { ...(schema.data?.caption_presets[key] ?? {}), preset: key } as Partial<EditSettings["captions"]> });
  return (
    <div className="space-y-4">
      <Switch checked={c.enabled} onChange={(v) => setC({ enabled: v })} label="Burn captions into the video" />
      <div className="grid grid-cols-2 gap-3">
        <Field label="Caption preset"><Select value={c.preset} onChange={(e) => pickPreset(e.target.value)}>
          {Object.entries(CAPTION_PRESET_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Animation"><Select value={c.animation} onChange={(e) => setC({ animation: e.target.value as EditSettings["captions"]["animation"] })}>
          <option value="none">None</option><option value="word">Word-by-word highlight</option><option value="pop">Pop in</option></Select></Field>
        <Field label="Font"><Select value={c.font} onChange={(e) => setC({ font: e.target.value })}>
          {(schema.data?.fonts ?? ["Inter"]).map((f) => <option key={f}>{f}</option>)}</Select></Field>
        <Field label="Weight"><Select value={c.weight} onChange={(e) => setC({ weight: e.target.value })}>
          {(schema.data?.weights ?? ["regular", "bold", "black"]).map((f) => <option key={f}>{f}</option>)}</Select></Field>
      </div>
      <p className="-mt-2 text-[11px] text-[#6b6b73]">Only Inter is bundled. Other fonts render only if installed on this computer.</p>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3">
        <Slider label="Size" min={24} max={140} value={c.size} onChange={(v) => setC({ size: v })} suffix="px" />
        <Slider label="Vertical position" min={0.05} max={0.95} step={0.01} value={c.position_y} onChange={(v) => setC({ position_y: v })} />
        <Slider label="Max words per line" min={1} max={10} value={c.max_words} onChange={(v) => setC({ max_words: v })} />
        <Slider label="Outline width" min={0} max={14} value={c.outline_width} onChange={(v) => setC({ outline_width: v })} />
      </div>
      <div className="grid grid-cols-3 gap-3">
        <ColorInput label="Text colour" value={c.primary_color} onChange={(v) => setC({ primary_color: v })} />
        <ColorInput label="Highlight colour" value={c.highlight_color} onChange={(v) => setC({ highlight_color: v })} />
        <ColorInput label="Outline colour" value={c.outline_color} onChange={(v) => setC({ outline_color: v })} />
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Switch checked={c.uppercase} onChange={(v) => setC({ uppercase: v })} label="UPPERCASE" />
        <Switch checked={c.keyword_emphasis} onChange={(v) => setC({ keyword_emphasis: v })} label="Emphasise keywords" />
        <Switch checked={c.box} onChange={(v) => setC({ box: v })} label="Background box" />
      </div>
      {c.box && <Slider label="Box opacity" min={0.1} max={1} step={0.05} value={c.box_opacity} onChange={(v) => setC({ box_opacity: v })} />}
    </div>
  );
}

export function LayoutPanel({ s, set }: P) {
  const l = s.layout;
  const setL = (p: DeepPartial<EditSettings["layout"]>) => set({ layout: p });
  return (
    <div className="space-y-4">
      <Field label="Layout" hint="Auto picks tracked crop when faces are found, a blurred background when not.">
        <Select value={l.mode} onChange={(e) => setL({ mode: e.target.value as EditSettings["layout"]["mode"] })}>
          <option value="auto">Auto</option><option value="fill">Fill (crop to frame)</option><option value="blur">Blurred background</option><option value="split">Split screen (two people)</option></Select></Field>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Switch checked={l.track} onChange={(v) => setL({ track: v })} label="Follow the speaker" />
      </div>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3">
        <Slider label="Slow zoom" min={0} max={0.15} step={0.01} value={l.zoom} onChange={(v) => setL({ zoom: v })} />
        <Slider label="Background blur" min={5} max={60} value={l.blur_strength} onChange={(v) => setL({ blur_strength: v })} />
      </div>
      {l.mode === "split" && (
        <Field label="Split background"><Select value={l.split_background} onChange={(e) => setL({ split_background: e.target.value as "blur" | "black" })}>
          <option value="black">Black</option><option value="blur">Blurred source</option></Select></Field>
      )}
    </div>
  );
}

export function AudioPanel({ s, set }: P) {
  const a = s.audio;
  const setA = (p: Partial<EditSettings["audio"]>) => set({ audio: p });
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted">Original audio is always kept. Silence and filler removal are deliberately conservative: only pauses longer than the threshold are shortened (never removed), and only known filler words are cut.</p>
      <Switch checked={a.normalize} onChange={(v) => setA({ normalize: v })} label="Normalise loudness" />
      {a.normalize && <Slider label="Target loudness" min={-24} max={-10} value={a.target_lufs} onChange={(v) => setA({ target_lufs: v })} suffix=" LUFS" />}
      <Switch checked={a.denoise} onChange={(v) => setA({ denoise: v })} label="Noise reduction" />
      <Switch checked={a.remove_silence} onChange={(v) => setA({ remove_silence: v })} label="Shorten long pauses" />
      {a.remove_silence && (
        <div className="grid grid-cols-2 gap-3 pl-1">
          <Field label="Only pauses longer than (s)"><NumberInput value={a.silence_min} onChange={(v) => setA({ silence_min: v })} min={0.6} max={5} step={0.1} /></Field>
          <Field label="Shorten them to (s)"><NumberInput value={a.silence_keep} onChange={(v) => setA({ silence_keep: v })} min={0.15} max={2} step={0.05} /></Field>
        </div>
      )}
      <Switch checked={a.remove_fillers} onChange={(v) => setA({ remove_fillers: v })} label="Remove filler words (um, uh, ăă …)" />
    </div>
  );
}

export function TitlePanel({ s, set, clipTitle }: P & { clipTitle?: string }) {
  const t = s.title;
  const setT = (p: Partial<EditSettings["title"]>) => set({ title: p });
  return (
    <div className="space-y-4">
      <Switch checked={t.enabled} onChange={(v) => setT({ enabled: v })} label="Show a hook title at the start" />
      <Field label="Title text" hint={`Leave empty to use the clip title${clipTitle ? `: “${clipTitle}”` : ""}. Titles should reflect what is actually said.`}>
        <Input value={t.text} onChange={(e) => setT({ text: e.target.value })} placeholder={clipTitle ?? ""} /></Field>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3">
        <Slider label="Visible for" min={1} max={10} step={0.5} value={t.duration} onChange={(v) => setT({ duration: v })} suffix="s" />
        <Slider label="Size" min={24} max={120} value={t.size} onChange={(v) => setT({ size: v })} suffix="px" />
        <Slider label="Vertical position" min={0.05} max={0.95} step={0.01} value={t.position_y} onChange={(v) => setT({ position_y: v })} />
      </div>
      <div className="flex gap-6"><Switch checked={t.box} onChange={(v) => setT({ box: v })} label="Background box" /></div>
      <ColorInput label="Colour" value={t.color} onChange={(v) => setT({ color: v })} />
    </div>
  );
}

export function EncodePanel({ s, set }: P) {
  const e = s.encode;
  const setE = (p: Partial<EditSettings["encode"]>) => set({ encode: p });
  return (
    <div className="grid grid-cols-2 gap-3">
      <Field label="Resolution (short side)"><Select value={e.resolution} onChange={(x) => setE({ resolution: Number(x.target.value) })}>{[720, 1080, 1440].map((r) => <option key={r} value={r}>{r}p</option>)}</Select></Field>
      <Field label="Frame rate"><Select value={e.fps} onChange={(x) => setE({ fps: Number(x.target.value) })}><option value={0}>Keep source</option>{[24, 25, 30, 50, 60].map((r) => <option key={r} value={r}>{r} fps</option>)}</Select></Field>
      <Field label="Codec"><Select value={e.codec} onChange={(x) => setE({ codec: x.target.value })}><option value="h264">H.264 (most compatible)</option><option value="h265">H.265 / HEVC</option><option value="vp9">VP9</option></Select></Field>
      <Field label="Quality (CRF, lower = better)"><NumberInput value={e.crf} onChange={(v) => setE({ crf: v })} min={14} max={35} /></Field>
      <Field label="Audio bitrate"><Select value={e.audio_bitrate} onChange={(x) => setE({ audio_bitrate: x.target.value })}>{["96k", "128k", "192k", "256k", "320k"].map((r) => <option key={r}>{r}</option>)}</Select></Field>
    </div>
  );
}


/** Pick an uploaded logo/music file, upload a new one, or remove one. Assets are shared by every clip and preset. */
function AssetPicker({ kind, value, onChange }: { kind: "logo" | "music"; value: number | null; onChange: (id: number | null) => void }) {
  const q = useQuery(["assets", kind], () => api.assets(kind));
  const { push } = useToast();
  const { run } = useAction();
  const file = useRef<HTMLInputElement>(null);
  const [prog, setProg] = useState<number | null>(null);
  const accept = kind === "logo" ? "image/png,image/jpeg,image/webp,image/svg+xml,.png,.jpg,.jpeg,.webp" : "audio/*,.mp3,.wav,.m4a,.aac,.ogg,.flac";
  const pick = async (f: File | undefined) => {
    if (!f) return;
    setProg(0);
    try {
      const a = await api.uploadAsset(kind, f, setProg).promise;
      await q.refetch();
      onChange(a.id);
      push(`${kind === "logo" ? "Logo" : "Track"} “${a.name}” uploaded`, "success");
    } catch (e) { push(e instanceof Error ? e.message : String(e), "error"); }
    finally { setProg(null); if (file.current) file.current.value = ""; }
  };
  const remove = async (a: Asset) => {
    const force = a.in_use > 0;
    if (force && !confirm(`“${a.name}” is used by ${a.in_use} clip(s) or preset(s). Those will fail to render until you pick another file. Delete anyway?`)) return;
    if (!force && !confirm(`Delete “${a.name}”?`)) return;
    const ok = await run(async () => { await api.deleteAsset(a.id, force); return true; }, `Deleted “${a.name}”`);
    if (ok) { if (value === a.id) onChange(null); q.refetch(); }
  };
  const list = q.data ?? [];
  const cur = list.find((a) => a.id === value);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <Select value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} className="flex-1">
          <option value="">{list.length ? `Choose a ${kind === "logo" ? "logo" : "track"}…` : `No ${kind === "logo" ? "logos" : "tracks"} uploaded yet`}</option>
          {list.map((a) => <option key={a.id} value={a.id}>{a.name}{a.duration ? ` · ${Math.round(a.duration)}s` : a.width ? ` · ${a.width}px` : ""}</option>)}
        </Select>
        <input ref={file} type="file" accept={accept} className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
        <Button onClick={() => file.current?.click()} disabled={prog !== null}><Upload className="h-3.5 w-3.5" />Upload</Button>
        {cur && <Button variant="ghost" onClick={() => remove(cur)} title="Delete this file"><Trash2 className="h-3.5 w-3.5" /></Button>}
      </div>
      {prog !== null && <Progress value={prog} />}
      {cur && kind === "logo" && (
        // eslint-disable-next-line @next/next/no-img-element
        <div className="flex items-center gap-3 rounded-md border border-line bg-[#0e0e10] p-2"><img src={url(cur.url)} alt="" className="h-10 w-10 rounded object-contain" />
          <span className="text-xs text-muted">{cur.name} · {fmtBytes(cur.size_bytes)}</span></div>
      )}
      {cur && kind === "music" && (
        <div className="flex items-center gap-3 rounded-md border border-line bg-[#0e0e10] p-2"><Music className="h-4 w-4 text-muted" />
          <audio src={url(cur.url)} controls preload="none" className="h-8 flex-1" /></div>
      )}
      <p className="text-[11px] text-[#6b6b73]">{kind === "logo" ? "PNG with a transparent background works best. " : "Only use music you have the rights to. "}Files stay on this computer.</p>
    </div>
  );
}

const POSITIONS: [LogoPosition, string][] = [["top_left", "Top left"], ["top_right", "Top right"], ["bottom_left", "Bottom left"], ["bottom_right", "Bottom right"], ["center", "Centre"]];

export function BrandingPanel({ s, set }: P) {
  const b = s.branding;
  const setLogo = (p: Partial<EditSettings["branding"]["logo"]>) => set({ branding: { logo: p } });
  const setBar = (p: Partial<EditSettings["branding"]["progress_bar"]>) => set({ branding: { progress_bar: p } });
  return (
    <div className="space-y-5">
      <section className="space-y-3">
        <Switch checked={b.logo.enabled} onChange={(v) => setLogo({ enabled: v })} label="Logo / watermark" />
        {b.logo.enabled && (
          <div className="space-y-3 pl-1">
            <AssetPicker kind="logo" value={b.logo.asset_id} onChange={(id) => setLogo({ asset_id: id })} />
            {!b.logo.asset_id && <p className="text-xs text-warn">Choose or upload a logo, otherwise the clip cannot be rendered.</p>}
            <div className="grid grid-cols-2 gap-3">
              <Field label="Position"><Select value={b.logo.position} onChange={(e) => setLogo({ position: e.target.value as LogoPosition })}>{POSITIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
              <Field label="Show"><Select value={b.logo.show} onChange={(e) => setLogo({ show: e.target.value as "always" | "first" })}><option value="always">Whole clip</option><option value="first">First seconds only</option></Select></Field>
            </div>
            {b.logo.show === "first" && <Slider label="Visible for" min={1} max={20} step={0.5} value={b.logo.seconds} onChange={(v) => setLogo({ seconds: v })} suffix="s" />}
            <div className="grid grid-cols-3 gap-x-4 gap-y-3">
              <Slider label="Size (of width)" min={0.05} max={0.5} step={0.01} value={b.logo.size} onChange={(v) => setLogo({ size: v })} />
              <Slider label="Opacity" min={0.1} max={1} step={0.05} value={b.logo.opacity} onChange={(v) => setLogo({ opacity: v })} />
              <Slider label="Margin" min={0} max={0.15} step={0.01} value={b.logo.margin} onChange={(v) => setLogo({ margin: v })} />
            </div>
          </div>
        )}
      </section>
      <section className="space-y-3">
        <Switch checked={b.progress_bar.enabled} onChange={(v) => setBar({ enabled: v })} label="Progress bar (fills as the clip plays)" />
        {b.progress_bar.enabled && (
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 pl-1">
            <ColorInput label="Colour" value={b.progress_bar.color} onChange={(v) => setBar({ color: v })} />
            <Field label="Position"><Select value={b.progress_bar.position} onChange={(e) => setBar({ position: e.target.value as "top" | "bottom" })}><option value="bottom">Bottom</option><option value="top">Top</option></Select></Field>
            <Slider label="Thickness" min={2} max={30} value={b.progress_bar.height} onChange={(v) => setBar({ height: v })} suffix="px" />
            <Slider label="Opacity" min={0.2} max={1} step={0.05} value={b.progress_bar.opacity} onChange={(v) => setBar({ opacity: v })} />
          </div>
        )}
      </section>
    </div>
  );
}

export function MusicPanel({ s, set }: P) {
  const m = s.music;
  const setM = (p: Partial<EditSettings["music"]>) => set({ music: p });
  return (
    <div className="space-y-4">
      <Switch checked={m.enabled} onChange={(v) => setM({ enabled: v })} label="Background music" />
      {m.enabled && (
        <div className="space-y-3 pl-1">
          <AssetPicker kind="music" value={m.asset_id} onChange={(id) => setM({ asset_id: id })} />
          {!m.asset_id && <p className="text-xs text-warn">Choose or upload a track, otherwise the clip cannot be rendered.</p>}
          <Slider label="Music level vs. speech" min={-40} max={-6} value={m.level_db} onChange={(v) => setM({ level_db: v })} suffix=" dB" />
          <p className="-mt-1 text-[11px] text-[#6b6b73]">The track is looped to the clip length and levelled first, so −18 dB means 18 dB quieter than the speech whatever the file’s own volume.</p>
          <Switch checked={m.duck} onChange={(v) => setM({ duck: v })} label="Lower the music while someone speaks (ducking)" />
          {m.duck && <Slider label="Duck by" min={3} max={20} value={m.duck_db} onChange={(v) => setM({ duck_db: v })} suffix=" dB" />}
          <div className="grid grid-cols-2 gap-x-4 gap-y-3">
            <Slider label="Fade in" min={0} max={5} step={0.1} value={m.fade_in} onChange={(v) => setM({ fade_in: v })} suffix="s" />
            <Slider label="Fade out" min={0} max={5} step={0.1} value={m.fade_out} onChange={(v) => setM({ fade_out: v })} suffix="s" />
          </div>
        </div>
      )}
    </div>
  );
}
