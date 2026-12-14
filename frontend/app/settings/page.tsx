"use client";
import { CheckCircle2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorBox, Loading, PageHeader, Slider, useAction } from "@/components/ui";
import { StorageCard } from "@/components/storage-card";
import { api, type AiSelfTest } from "@/lib/api";
import { useQuery } from "@/lib/hooks";

const DIMS: Record<string, string> = { emotion: "Emotional impact", hook: "Hook strength", standalone: "Standalone context", interest: "Audience interest", story: "Story structure", value: "Emotional / informational value" };
const ENV: [string, string][] = [
  ["ANTHROPIC_API_KEY", "Moment detection with Claude. Never leaves the backend."], ["OPENAI_API_KEY", "Moment detection (OpenAI or compatible) and/or cloud transcription."],
  ["OPENAI_BASE_URL", "Point the OpenAI client at any compatible server (e.g. a local Ollama)."], ["CLIPFACTORY_LLM_PROVIDER", "auto | anthropic | openai | rules. “rules” is lower quality and only used if you choose it."],
  ["CLIPFACTORY_STT_PROVIDER", "faster-whisper (local, default) | openai"], ["CLIPFACTORY_WHISPER_MODEL", "tiny … large-v3. Use medium or large-v3 for good Romanian."],
  ["CLIPFACTORY_RENDER_CONCURRENCY", "How many clips render at once (default 2)."], ["CLIPFACTORY_DATA_DIR", "Where the database, videos and exports live."], ["HF_TOKEN", "Optional: speaker identification via pyannote."],
];

function Ok({ ok }: { ok: boolean }) { return ok ? <CheckCircle2 className="h-4 w-4 text-accent" /> : <XCircle className="h-4 w-4 text-danger" />; }

export default function Page() {
  const sys = useQuery(["system"], () => api.system(), { interval: 15000 });
  const w = useQuery(["weights"], () => api.weights());
  const [raw, setRaw] = useState<Record<string, number> | null>(null);
  const { run, busy } = useAction();
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<AiSelfTest | null>(null);
  useEffect(() => { if (w.data && !raw) setRaw(Object.fromEntries(Object.entries(w.data.weights).map(([k, v]) => [k, Math.round(v * 100)]))); }, [w.data, raw]);
  if (sys.loading && !sys.data) return <Loading />;
  if (sys.error && !sys.data) return <ErrorBox message={sys.error} onRetry={sys.refetch} />;
  const s = sys.data!;
  const total = raw ? Object.values(raw).reduce((a, b) => a + b, 0) || 1 : 1;
  return (
    <div className="max-w-4xl">
      <PageHeader title="Settings & system status" subtitle="What this installation can actually do right now." />
      <div className="grid grid-cols-2 gap-4">
        <Card className="p-4">
          <h2 className="mb-3 text-sm font-medium">FFmpeg</h2>
          <div className="space-y-1.5 text-[13px]"><div className="flex items-center gap-2"><Ok ok={s.ffmpeg.ffmpeg} />ffmpeg</div><div className="flex items-center gap-2"><Ok ok={s.ffmpeg.ffprobe} />ffprobe</div></div>
          {!(s.ffmpeg.ffmpeg && s.ffmpeg.ffprobe) && <p className="mt-2 text-xs text-danger">FFmpeg was not found. Nothing can be imported or rendered without it. (The Windows installer ships its own copy; if you see this, reinstall Clip Factory.)</p>}
          <h2 className="mb-2 mt-4 text-sm font-medium">Concurrency</h2>
          <div className="flex flex-wrap gap-1.5">{Object.entries(s.concurrency).map(([k, v]) => <Badge key={k}>{k}: {v}</Badge>)}</div>
          <p className="mt-3 text-[11px] text-muted">Data folder: <code>{s.data_dir}</code> · database: {s.database}</p>
        </Card>
        <Card className="p-4">
          <h2 className="mb-3 text-sm font-medium">Speech-to-text</h2>
          <div className="space-y-2">{Object.entries(s.stt).map(([k, v]) => (
            <div key={k} className="flex items-start gap-2 text-[13px]"><Ok ok={v.available} /><div><div>{k} {v.selected && <Badge tone="info">selected</Badge>}</div><div className="text-xs text-muted">{v.detail}</div></div></div>))}</div>
        </Card>
        {s.ai && (
          <Card className="col-span-2 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-medium">Built-in AI engine {s.ai.models.offline && <Badge tone="info">offline mode</Badge>}</h2>
              <Button size="sm" loading={testing} onClick={async () => { setTesting(true); try { setTest(await api.aiSelfTest()); } catch (e) { setTest({ ok: false, error: (e as Error).message }); } finally { setTesting(false); } }}>Run self-test</Button>
            </div>
            <div className="grid grid-cols-3 gap-3 text-[13px]">
              <div className="flex items-start gap-2"><Ok ok={s.ai.models.whisper.length > 0} /><div>Speech recognition<div className="text-xs text-muted">{s.ai.models.whisper.join(", ") || "not installed"} · {s.ai.whisper_plan.device.toUpperCase()} ({s.ai.whisper_plan.compute_type})</div></div></div>
              <div className="flex items-start gap-2"><Ok ok={s.ai.models.llm.length > 0 && s.ai.models.llama_cpu} /><div>Moment-detection model<div className="text-xs text-muted">{s.ai.models.llm.join(", ") || "not installed"}{s.ai.models.llama_cuda ? " · NVIDIA build present" : ""}</div></div></div>
              <div className="flex items-start gap-2"><Ok ok={s.ai.models.integrity.problems.length === 0} /><div>Files<div className="text-xs text-muted">{s.ai.models.integrity.checked ? `${s.ai.models.integrity.checked} files checked` : s.ai.models.integrity.note ?? "no checksum list"}</div></div></div>
            </div>
            <p className="mt-3 text-xs text-muted">Hardware: {s.ai.hardware.cpu_name} · {s.ai.hardware.physical_cores} cores · {Math.round(s.ai.hardware.ram_mb / 1024)} GB RAM · {s.ai.hardware.gpus.length ? s.ai.hardware.gpus.map((g) => `${g.name} (${Math.round(g.vram_mb / 1024)} GB)`).join(", ") : "no NVIDIA GPU (CPU mode)"}</p>
            {[...s.ai.models.problems, ...s.ai.models.integrity.problems].map((p) => <p key={p} className="mt-2 rounded-md border border-[#52411c] bg-[#221b0d] px-3 py-2 text-xs text-warn">{p}</p>)}
            {test && <p className={`mt-2 rounded-md border px-3 py-2 text-xs ${test.ok ? "border-[#1d4a33] bg-[#0f2219] text-accent" : "border-[#5a2323] bg-[#241010] text-danger"}`}>{test.ok ? `Self-test passed: ${test.model} on ${test.backend}${test.gpu_layers ? ` (${test.gpu_layers} layers on GPU)` : ""} answered in ${test.seconds}s.` : `Self-test failed: ${test.error}`}</p>}
          </Card>
        )}
        <Card className="col-span-2 p-4">
          <h2 className="mb-3 text-sm font-medium">Moment detection (LLM)</h2>
          <div className="grid grid-cols-4 gap-3 text-[13px]">
            <div className="flex items-start gap-2"><Ok ok={!!s.llm.local?.available} /><div>Built-in (local, offline)<div className="text-xs text-muted">{s.llm.local?.available ? s.llm.local.models.join(", ") : s.llm.local?.detail}</div></div></div>
            <div className="flex items-start gap-2"><Ok ok={s.llm.anthropic.available} /><div>Anthropic<div className="text-xs text-muted">{s.llm.anthropic.available ? s.llm.anthropic.model : "ANTHROPIC_API_KEY not set"}</div></div></div>
            <div className="flex items-start gap-2"><Ok ok={s.llm.openai.available} /><div>OpenAI-compatible<div className="text-xs text-muted">{s.llm.openai.available ? s.llm.openai.model : "OPENAI_API_KEY not set"}</div></div></div>
            <div className="flex items-start gap-2"><Ok ok /><div>Rule-based<div className="text-xs text-muted">Lower quality. Only if you choose it explicitly.</div></div></div>
          </div>
          {s.llm.active ? <p className="mt-3 text-xs text-muted">Active provider: <b className="text-fg">{s.llm.active}</b></p> : <p className="mt-3 rounded-md border border-[#52411c] bg-[#221b0d] px-3 py-2 text-xs text-warn">{s.llm.problem}</p>}
        </Card>
        <Card className="col-span-2 p-4">
          <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-medium">Scoring weights</h2>
            <Button size="sm" variant="primary" loading={busy} onClick={() => raw && run(async () => { await api.saveWeights(raw); await w.refetch(); }, "Weights saved")}>Save weights</Button></div>
          <p className="mb-3 text-xs text-muted">How the 0–100 score is built. Weights are relative and normalised. It is an internal prioritisation score, not a guarantee of performance. Applies to the next analysis.</p>
          {raw && <div className="grid grid-cols-2 gap-x-6 gap-y-3">{Object.keys(DIMS).map((k) => <Slider key={k} label={`${DIMS[k]} — ${Math.round((raw[k] / total) * 100)}%`} min={0} max={100} value={raw[k] ?? 0} onChange={(v) => setRaw({ ...raw, [k]: v })} />)}</div>}
        </Card>
        <StorageCard />
        <Card className="col-span-2 p-4">
          <h2 className="mb-1 text-sm font-medium">Configuration (.env)</h2>
          <p className="mb-3 text-xs text-muted">Keys are read only by the backend from the <code>.env</code> file next to <code>start.py</code>. They are never sent to the browser. Restart after editing.</p>
          <div className="grid grid-cols-[250px_1fr] gap-y-1.5 text-xs">{ENV.map(([k, d]) => (<div key={k} className="contents"><code className="text-fg">{k}</code><span className="text-muted">{d}</span></div>))}</div>
        </Card>
      </div>
    </div>
  );
}
