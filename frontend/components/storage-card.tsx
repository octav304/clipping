"use client";
import { useState } from "react";
import { api, type CleanupPlan, type CleanupResult } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtBytes } from "@/lib/utils";
import { Button, Card, Checkbox, ErrorBox, Loading, NumberInput, useAction } from "./ui";

const KIND: Record<string, { label: string; help: string }> = {
  rejected_renders: { label: "Renders of rejected clips", help: "The rendered video files only. The clip stays in your library and can be rendered again." },
  old_exports: { label: "Old export files", help: "Export ZIPs/videos older than the number of days below. The clips themselves are not touched." },
  orphans: { label: "Leftover files", help: "Files on disk that nothing in the database refers to any more (for example after a crash)." },
  tmp: { label: "Temporary files", help: "Work files of jobs that are no longer running (older than one hour)." },
};
const COLORS: Record<string, string> = { sources: "#4ade80", clips: "#60a5fa", exports: "#fbbf24", assets: "#c084fc", tmp: "#6b7280", database: "#f472b6" };
const NAMES: Record<string, string> = { sources: "Source videos", clips: "Rendered clips", exports: "Exports", assets: "Logos & music", tmp: "Temporary", database: "Database" };

export function StorageCard() {
  const q = useQuery(["storage"], () => api.storage());
  const [kinds, setKinds] = useState<string[]>([]);
  const [days, setDays] = useState(30);
  const [plan, setPlan] = useState<CleanupPlan | null>(null);
  const [done, setDone] = useState<CleanupResult | null>(null);
  const { run, busy } = useAction();
  if (q.loading && !q.data) return <Card className="col-span-2 p-4"><Loading label="Measuring disk usage…" /></Card>;
  if (q.error && !q.data) return <Card className="col-span-2 p-4"><ErrorBox message={q.error} onRetry={q.refetch} /></Card>;
  const u = q.data!;
  const total = u.app_total || 1;
  const cats = Object.entries(u.categories).filter(([, v]) => v > 0);
  const toggle = (k: string, on: boolean) => { setKinds(on ? [...kinds, k] : kinds.filter((x) => x !== k)); setPlan(null); setDone(null); };
  const preview = async () => { const r = await run(() => api.cleanup({ kinds, older_than_days: days, dry_run: true })); if (r) { setPlan(r as CleanupPlan); setDone(null); } };
  const planBytes = plan ? Object.values(plan.plan).reduce((a, b) => a + b.bytes, 0) : 0;
  const planCount = plan ? Object.values(plan.plan).reduce((a, b) => a + b.count, 0) : 0;
  const apply = async () => {
    if (!confirm(`Permanently delete ${planCount} item(s) (${fmtBytes(planBytes)})? This cannot be undone.`)) return;
    const r = await run(() => api.cleanup({ kinds, older_than_days: days, dry_run: false }));
    if (r) { setDone(r as CleanupResult); setPlan(null); setKinds([]); q.refetch(); }
  };
  return (
    <Card className="col-span-2 p-4">
      <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-medium">Storage</h2>
        <span className="text-xs text-muted">{fmtBytes(u.disk.free)} free of {fmtBytes(u.disk.total)} on this disk</span></div>
      <div className="flex h-2.5 overflow-hidden rounded bg-[#202024]" role="img" aria-label="Disk usage by category">
        {cats.map(([k, v]) => <div key={k} style={{ width: `${(v / total) * 100}%`, background: COLORS[k] ?? "#888" }} title={`${NAMES[k] ?? k}: ${fmtBytes(v)}`} />)}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {cats.map(([k, v]) => <span key={k} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: COLORS[k] ?? "#888" }} />{NAMES[k] ?? k} <span className="text-muted tabular">{fmtBytes(v)}</span></span>)}
        <span className="ml-auto text-muted">Clip Factory uses {fmtBytes(u.app_total)} in <code>{u.data_dir}</code></span>
      </div>
      {u.campaigns.length > 0 && (
        <table className="mt-4 w-full text-xs"><thead><tr className="text-left text-muted"><th className="py-1 font-normal">Campaign</th><th className="font-normal">Sources</th><th className="font-normal">Clips</th><th className="font-normal">Exports</th><th className="text-right font-normal">Total</th></tr></thead>
          <tbody>{u.campaigns.map((c) => <tr key={c.campaign_id} className="border-t border-line tabular"><td className="py-1.5">{c.name}</td><td>{fmtBytes(c.sources)}</td><td>{fmtBytes(c.clips)}</td><td>{fmtBytes(c.exports)}</td><td className="text-right">{fmtBytes(c.total)}</td></tr>)}</tbody></table>
      )}
      <div className="mt-5 border-t border-line pt-4">
        <div className="mb-1 text-[13px] font-medium">Free up space</div>
        <p className="mb-3 text-xs text-muted">Only things that can be recreated or that nothing uses are listed. Your original videos, approved clips and logos/music are never touched. You see exactly what will go before anything is deleted.</p>
        <div className="space-y-2">
          {Object.entries(KIND).map(([k, d]) => (
            <div key={k} className="flex items-start gap-3">
              <Checkbox checked={kinds.includes(k)} onChange={(v) => toggle(k, v)} />
              <div className="min-w-0 flex-1 cursor-pointer text-[13px]" onClick={() => toggle(k, !kinds.includes(k))}><div>{d.label} <span className="text-muted tabular">· {fmtBytes(u.reclaimable[k] ?? 0)}</span></div><div className="text-xs text-muted">{d.help}</div></div>
              {k === "old_exports" && <div className="flex items-center gap-1.5 text-xs text-muted"><span>older than</span><div className="w-20"><NumberInput value={days} min={0} max={3650} onChange={(v) => { setDays(v); setPlan(null); }} /></div><span>days</span></div>}
            </div>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-2">
          <Button disabled={kinds.length === 0} loading={busy} onClick={preview}>Preview</Button>
          {plan && <Button variant="danger" disabled={planCount === 0} loading={busy} onClick={apply}>Delete {planCount} item(s) · {fmtBytes(planBytes)}</Button>}
        </div>
        {plan && (
          <div className="mt-3 max-h-48 space-y-0.5 overflow-y-auto rounded-md border border-line bg-[#0e0e10] p-2 text-xs">
            {planCount === 0 ? <div className="text-muted">Nothing to remove for this selection.</div> :
              Object.entries(plan.plan).flatMap(([k, p]) => p.items.map((i, n) => <div key={k + n} className="flex justify-between gap-3"><span className="truncate">{KIND[k]?.label}: {i.label}</span><span className="tabular text-muted">{fmtBytes(i.bytes)}</span></div>))}
          </div>
        )}
        {done && (
          <div className="mt-3 rounded-md border border-[#1d4733] bg-[#0f2219] p-3 text-[13px]">
            Freed {fmtBytes(done.freed)} ({done.removed.length} item{done.removed.length === 1 ? "" : "s"}).
            {done.errors.length > 0 && <div className="mt-1 text-danger">{done.errors.length} could not be removed: {done.errors.map((e) => `${e.label} (${e.error})`).join("; ")}</div>}
          </div>
        )}
      </div>
    </Card>
  );
}
