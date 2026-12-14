"use client";
import { Copy, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { AudioPanel, BrandingPanel, CaptionsPanel, EncodePanel, LayoutPanel, MusicPanel, TitlePanel } from "@/components/settings-form";
import { Badge, Button, Card, ErrorBox, Field, Input, Loading, Modal, PageHeader, Tabs, useAction } from "@/components/ui";
import { api, type DeepPartial, type EditSettings, type Preset } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { deepMerge } from "@/lib/utils";

type Tab = "layout" | "captions" | "audio" | "music" | "branding" | "title" | "encode";

export default function Page() {
  const presets = useQuery(["presets"], () => api.presets());
  const schema = useQuery(["schema"], () => api.schema());
  const [editing, setEditing] = useState<{ id: number | null; name: string; description: string; settings: EditSettings } | null>(null);
  const [tab, setTab] = useState<Tab>("captions");
  const { run, busy } = useAction();

  const open = (p: Preset | null, duplicate = false) => {
    if (!schema.data) return;
    const base = deepMerge(schema.data.defaults, p?.settings ?? {});
    setEditing({ id: p && !duplicate ? p.id : null, name: p ? (duplicate ? `${p.name} (copy)` : p.name) : "", description: p?.description ?? "", settings: base });
  };
  const save = async () => {
    if (!editing) return;
    const { aspect, ...settings } = editing.settings; void aspect;
    const body = { name: editing.name.trim(), description: editing.description, settings };
    const r = await run(() => (editing.id ? api.updatePreset(editing.id, body) : api.createPreset(body)), "Preset saved");
    if (r) { setEditing(null); presets.refetch(); }
  };
  const set = (p: DeepPartial<EditSettings>) => setEditing((e) => (e ? { ...e, settings: deepMerge(e.settings, p) } : e));
  const sum = (s: DeepPartial<EditSettings>) => [s.layout?.mode && `layout ${s.layout.mode}`, s.captions?.preset && `${s.captions.preset} captions`, s.layout?.zoom ? "zoom" : null, s.title?.enabled ? "title" : null].filter(Boolean).join(" · ");

  return (
    <div>
      <PageHeader title="Editing presets" subtitle="A preset is a reusable bundle of layout, caption, title and audio settings. Apply it to a whole campaign or a selection of clips."
        actions={<Button variant="primary" disabled={!schema.data} onClick={() => open(null)}><Plus className="h-4 w-4" />New preset</Button>} />
      {presets.loading && !presets.data ? <Loading /> : presets.error && !presets.data ? <ErrorBox message={presets.error} onRetry={presets.refetch} /> : (
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
          {presets.data!.map((p) => (
            <Card key={p.id} className="flex flex-col p-4">
              <div className="flex items-start justify-between gap-2"><div className="font-medium">{p.name}</div>{p.builtin ? <Badge>built-in</Badge> : <Badge tone="info">custom</Badge>}</div>
              <p className="mt-1 flex-1 text-xs text-muted">{p.description || "No description."}</p>
              <p className="mt-2 text-[11px] text-[#6b6b73]">{sum(p.settings)}</p>
              <div className="mt-3 flex gap-1.5">
                <Button size="sm" onClick={() => open(p, true)}><Copy className="h-3.5 w-3.5" />Duplicate</Button>
                {!p.builtin && <><Button size="sm" onClick={() => open(p)}><Pencil className="h-3.5 w-3.5" />Edit</Button>
                  <Button size="sm" variant="danger" onClick={() => { if (confirm(`Delete preset “${p.name}”? Clips keep their current settings.`)) run(async () => { await api.deletePreset(p.id); presets.refetch(); }, "Deleted"); }}><Trash2 className="h-3.5 w-3.5" /></Button></>}
              </div>
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!editing} onOpenChange={(o) => !o && setEditing(null)} wide="xl" title={editing?.id ? "Edit preset" : "New preset"} description="Applying a preset overwrites the clip's layout, caption, title, audio and encode settings."
        footer={<><Button onClick={() => setEditing(null)}>Cancel</Button><Button variant="primary" loading={busy} disabled={!editing?.name.trim()} onClick={save}>Save preset</Button></>}>
        {editing && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3"><Field label="Name"><Input value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} autoFocus /></Field>
              <Field label="Description"><Input value={editing.description} onChange={(e) => setEditing({ ...editing, description: e.target.value })} /></Field></div>
            <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ id: "captions", label: "Captions" }, { id: "layout", label: "Layout" }, { id: "audio", label: "Audio" }, { id: "music", label: "Music" }, { id: "branding", label: "Branding" }, { id: "title", label: "Title" }, { id: "encode", label: "Output" }]} />
            <div className="pt-1">
              {tab === "captions" && <CaptionsPanel s={editing.settings} set={set} />}
              {tab === "layout" && <LayoutPanel s={editing.settings} set={set} />}
              {tab === "audio" && <AudioPanel s={editing.settings} set={set} />}
              {tab === "music" && <MusicPanel s={editing.settings} set={set} />}
              {tab === "branding" && <BrandingPanel s={editing.settings} set={set} />}
              {tab === "title" && <TitlePanel s={editing.settings} set={set} />}
              {tab === "encode" && <EncodePanel s={editing.settings} set={set} />}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
