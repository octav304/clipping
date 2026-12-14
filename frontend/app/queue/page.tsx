"use client";
import { ChevronDown, ChevronRight, RotateCcw, Trash2, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { JobBar } from "@/components/status";
import { Badge, Button, Card, Empty, ErrorBox, Loading, PageHeader, Select, useAction } from "@/components/ui";
import { api, type Job } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtDate } from "@/lib/utils";

const TONE = { queued: "neutral", running: "info", succeeded: "good", failed: "bad", cancelled: "warn" } as const;

function Inner() {
  const sp = useSearchParams();
  const [status, setStatus] = useState(sp.get("status") ?? "");
  const [type, setType] = useState("");
  const q = useQuery(["jobs", status, type], () => api.jobs({ status: status || undefined, type: type || undefined, limit: 200 }), { interval: (d) => (d?.some((j) => j.status === "running" || j.status === "queued") ? 1200 : 5000) });
  const [open, setOpen] = useState<number | null>(null);
  const log = useQuery(["job-log", open], () => api.job(open!), { enabled: open != null, interval: 2000 });
  const { run } = useAction();
  const jobs = q.data ?? [];
  const act = (fn: () => Promise<unknown>, ok?: string) => run(async () => { await fn(); await q.refetch(); }, ok);
  return (
    <div>
      <PageHeader title="Processing queue" subtitle="Jobs survive restarts: anything interrupted resumes automatically. Progress shown is measured, never simulated."
        actions={<>
          <Button onClick={() => act(() => api.retryFailed(), "Retrying failed jobs")}><RotateCcw className="h-4 w-4" />Retry failed</Button>
          <Button onClick={() => { if (confirm("Cancel every queued and running job?")) act(() => api.cancelAll(), "Cancelled"); }}><X className="h-4 w-4" />Cancel all</Button>
          <Button onClick={() => act(() => api.clearFinished(), "Cleared")}><Trash2 className="h-4 w-4" />Clear finished</Button></>} />
      <div className="mb-4 flex gap-3">
        <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="">All statuses</option><option value="queued,running">Active</option><option value="failed">Failed</option><option value="succeeded">Succeeded</option><option value="cancelled">Cancelled</option></Select>
        <Select className="w-44" value={type} onChange={(e) => setType(e.target.value)} aria-label="Type"><option value="">All types</option>{["render_clip", "transcribe", "analyze", "export", "ingest", "proxy", "import_url"].map((t) => <option key={t}>{t}</option>)}</Select>
      </div>
      {q.loading && !q.data ? <Loading /> : q.error && !q.data ? <ErrorBox message={q.error} onRetry={q.refetch} /> : jobs.length === 0 ? <Empty title="Queue is empty" /> : (
        <Card className="divide-y divide-line">
          {jobs.map((j: Job) => (
            <div key={j.id}>
              <div className="flex items-center gap-3 px-3 py-2.5">
                <button onClick={() => setOpen(open === j.id ? null : j.id)} aria-label="Toggle log" className="text-muted hover:text-fg">{open === j.id ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</button>
                <span className="w-10 text-xs text-muted tabular">#{j.id}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px]">{j.label || j.type}</div>
                  <div className="text-[11px] text-muted">{j.type} · {fmtDate(j.created_at)}{j.attempts > 1 ? ` · attempt ${j.attempts}` : ""}</div>
                  {j.error && <div className="mt-0.5 line-clamp-2 text-xs text-danger">{j.error}</div>}
                </div>
                <div className="w-56">{(j.status === "running" || j.status === "queued") ? <JobBar job={j} /> : <span className="text-xs text-muted">{j.message}</span>}</div>
                <Badge tone={TONE[j.status]}>{j.status}</Badge>
                <div className="flex w-16 justify-end gap-1">
                  {(j.status === "running" || j.status === "queued") && <Button size="icon" variant="ghost" aria-label="Cancel" onClick={() => act(() => api.cancelJob(j.id))}><X className="h-4 w-4" /></Button>}
                  {(j.status === "failed" || j.status === "cancelled") && <Button size="icon" variant="ghost" aria-label="Retry" onClick={() => act(() => api.retryJob(j.id), "Re-queued")}><RotateCcw className="h-4 w-4" /></Button>}
                </div>
              </div>
              {open === j.id && <pre className="max-h-64 overflow-auto border-t border-line bg-[#0b0b0c] px-4 py-3 font-mono text-[11px] leading-relaxed text-[#b4b4bb]">{log.data?.log || (log.loading ? "Loading…" : "No log output.")}</pre>}
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
export default function Page() { return <Suspense fallback={<Loading />}><Inner /></Suspense>; }
