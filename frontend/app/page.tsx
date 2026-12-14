"use client";
import { ArrowRight, FolderPlus } from "lucide-react";
import Link from "next/link";
import { JobBar, StageChip } from "@/components/status";
import { Badge, Button, Card, Empty, ErrorBox, Loading, PageHeader, useAction } from "@/components/ui";
import { api, url, type Job } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtTime } from "@/lib/utils";

function Stat({ label, value, tone, href }: { label: string; value: number; tone?: "bad" | "good"; href?: string }) {
  const body = (
    <Card className="px-4 py-3.5 transition-colors hover:bg-panel2">
      <div className="text-xs text-muted">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular ${tone === "bad" && value > 0 ? "text-danger" : tone === "good" && value > 0 ? "text-accent" : ""}`}>{value}</div>
    </Card>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export default function Dashboard() {
  const q = useQuery(["dashboard"], () => api.dashboard(), { interval: (d) => (d && d.queue.length ? 1500 : 6000) });
  const { run } = useAction();
  if (q.loading && !q.data) return <Loading />;
  if (q.error && !q.data) return <ErrorBox message={q.error} onRetry={q.refetch} />;
  const d = q.data!;
  const s = d.stats;
  const cancel = (j: Job) => run(async () => { await api.cancelJob(j.id); await q.refetch(); });
  return (
    <div>
      <PageHeader title="Dashboard" subtitle="Everything below is live data from your local database."
        actions={<Link href="/campaigns/?new=1"><Button variant="primary"><FolderPlus className="h-4 w-4" />New campaign</Button></Link>} />
      <div className="grid grid-cols-3 gap-3 xl:grid-cols-6">
        <Stat label="Total projects" value={s.total_projects} href="/campaigns/" />
        <Stat label="Active campaigns" value={s.active_campaigns} href="/campaigns/" />
        <Stat label="Clips generated" value={s.total_clips} href="/library/" />
        <Stat label="Approved clips" value={s.approved_clips} tone="good" href="/library/?approval=approved" />
        <Stat label="Pending review" value={s.pending_review} href="/library/?approval=pending" />
        <Stat label="Failed jobs" value={s.failed_jobs} tone="bad" href="/queue/?status=failed" />
      </div>

      <div className="mt-6 grid grid-cols-5 gap-6">
        <section className="col-span-3">
          <h2 className="mb-2.5 text-[13px] font-medium">Recent projects</h2>
          {d.recent_projects.length === 0 ? (
            <Empty title="No videos yet" body="Create a campaign, then import a long video to start finding moments." action={<Link href="/campaigns/?new=1"><Button variant="primary">Create a campaign</Button></Link>} />
          ) : (
            <Card className="divide-y divide-line">
              {d.recent_projects.map((v) => (
                <Link key={v.id} href={`/campaign/?id=${v.campaign_id}`} className="flex items-center gap-3 px-3 py-2.5 hover:bg-panel2">
                  <div className="h-12 w-20 shrink-0 overflow-hidden rounded bg-black">
                    {v.thumbnail_url && /* eslint-disable-next-line @next/next/no-img-element */ <img src={url(v.thumbnail_url)} alt="" className="h-full w-full object-cover" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[13px] font-medium">{v.filename}</div>
                    <div className="mt-0.5 truncate text-xs text-muted">{v.campaign_name} · {fmtTime(v.duration)} · {v.clip_count} clips · {v.candidate_count} moments</div>
                  </div>
                  <div className="hidden shrink-0 gap-1 xl:flex">
                    <StageChip stage={v.import_status} label="Import" error={v.error} />
                    <StageChip stage={v.transcript_status} label="Transcript" error={v.error} />
                    <StageChip stage={v.analysis_status} label="Analysis" error={v.error} />
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-muted" />
                </Link>
              ))}
            </Card>
          )}
        </section>

        <section className="col-span-2 space-y-6">
          <div>
            <div className="mb-2.5 flex items-center justify-between"><h2 className="text-[13px] font-medium">Processing queue</h2><Link href="/queue/" className="text-xs text-muted hover:text-fg">View all</Link></div>
            {d.queue.length === 0 ? <Card className="px-4 py-6 text-center text-[13px] text-muted">Nothing is processing.</Card> : (
              <Card className="divide-y divide-line">
                {d.queue.slice(0, 8).map((j) => (
                  <div key={j.id} className="px-3 py-2.5">
                    <div className="mb-1.5 flex items-center justify-between gap-2">
                      <span className="truncate text-[13px]">{j.label || j.type}</span>
                      <div className="flex items-center gap-2"><Badge tone={j.status === "running" ? "info" : "neutral"}>{j.status}</Badge>
                        <button onClick={() => cancel(j)} className="text-xs text-muted hover:text-danger">Cancel</button></div>
                    </div>
                    <JobBar job={j} />
                  </div>
                ))}
              </Card>
            )}
          </div>
          <div>
            <h2 className="mb-2.5 text-[13px] font-medium">Active campaigns</h2>
            {d.campaigns.length === 0 ? <Card className="px-4 py-6 text-center text-[13px] text-muted">No active campaigns.</Card> : (
              <Card className="divide-y divide-line">
                {d.campaigns.map((c) => (
                  <Link key={c.id} href={`/campaign/?id=${c.id}`} className="flex items-center justify-between px-3 py-2.5 hover:bg-panel2">
                    <div className="min-w-0"><div className="truncate text-[13px] font-medium">{c.name}</div><div className="text-xs text-muted">{c.creator || "—"} · {c.video_count} videos</div></div>
                    <div className="text-right text-xs text-muted tabular">{c.approved_count}/{c.clip_count} approved<div>target {c.target_clips}</div></div>
                  </Link>
                ))}
              </Card>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
