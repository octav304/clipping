"use client";
import { FolderPlus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { CampaignForm } from "@/components/campaign-form";
import { Badge, Button, Card, Empty, ErrorBox, Loading, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtDate } from "@/lib/utils";

function Inner() {
  const q = useQuery(["campaigns"], () => api.campaigns(), { interval: 8000 });
  const [open, setOpen] = useState(false);
  const sp = useSearchParams();
  const router = useRouter();
  useEffect(() => { if (sp.get("new")) setOpen(true); }, [sp]);
  return (
    <div>
      <PageHeader title="Campaigns" subtitle="Each campaign has its own sources, clips, requirements and exports."
        actions={<Button variant="primary" onClick={() => setOpen(true)}><FolderPlus className="h-4 w-4" />New campaign</Button>} />
      {q.loading && !q.data ? <Loading /> : q.error && !q.data ? <ErrorBox message={q.error} onRetry={q.refetch} /> :
        q.data!.length === 0 ? <Empty title="No campaigns yet" body="A campaign holds the rules (duration, hashtags, aspect ratio…) that every clip must follow." action={<Button variant="primary" onClick={() => setOpen(true)}>Create your first campaign</Button>} /> : (
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
            {q.data!.map((c) => (
              <Link key={c.id} href={`/campaign/?id=${c.id}`}>
                <Card className="h-full p-4 transition-colors hover:bg-panel2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0"><div className="truncate font-medium">{c.name}</div><div className="truncate text-xs text-muted">{c.creator || "No creator set"}</div></div>
                    <Badge tone={c.status === "active" ? "good" : "neutral"}>{c.status}</Badge>
                  </div>
                  {c.description && <p className="mt-2 line-clamp-2 text-xs text-muted">{c.description}</p>}
                  <div className="mt-3 grid grid-cols-4 gap-2 text-center">
                    {[["Videos", c.video_count], ["Clips", c.clip_count], ["Approved", c.approved_count], ["Exported", c.exported_count]].map(([l, v]) => (
                      <div key={l as string} className="rounded-md bg-[#0e0e10] py-1.5"><div className="text-base font-semibold tabular">{v}</div><div className="text-[10px] text-muted">{l}</div></div>
                    ))}
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5 text-[11px] text-muted">
                    <span>{c.aspect_ratio}</span><span>·</span><span>{c.min_duration}–{c.max_duration}s</span><span>·</span><span>target {c.target_clips}</span>
                    <span className="ml-auto">{fmtDate(c.updated_at)}</span>
                  </div>
                </Card>
              </Link>
            ))}
          </div>
        )}
      <CampaignForm open={open} onOpenChange={(o) => { setOpen(o); if (!o && sp.get("new")) router.replace("/campaigns/"); }} onSaved={(c) => router.push(`/campaign/?id=${c.id}`)} />
    </div>
  );
}
export default function Page() { return <Suspense fallback={<Loading />}><Inner /></Suspense>; }
