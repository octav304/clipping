"use client";
import { Pencil, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { CampaignForm } from "@/components/campaign-form";
import { ClipLibrary } from "@/components/clip-library";
import { ExportsTab } from "@/components/campaign/exports-tab";
import { Autopilot } from "@/components/campaign/autopilot";
import { Moments } from "@/components/campaign/moments";
import { Sources } from "@/components/campaign/sources";
import { Badge, Button, Card, ErrorBox, Input, Loading, Modal, Tabs, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { cn } from "@/lib/utils";

type Tab = "sources" | "moments" | "clips" | "exports" | "settings";

function Inner() {
  const id = Number(useSearchParams().get("id"));
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("sources");
  const camp = useQuery(["campaign", id], () => api.campaign(id), { enabled: !!id, interval: 5000 });
  const videos = useQuery(["videos", id], () => api.campaignVideos(id), { enabled: !!id, interval: (d) => (d?.some((v) => [v.import_status, v.proxy_status, v.transcript_status, v.analysis_status].some((s) => s === "queued" || s === "running")) ? 1500 : 8000) });
  const [edit, setEdit] = useState(false);
  const [del, setDel] = useState(false);
  const [typed, setTyped] = useState("");
  const { run, busy } = useAction();
  const cands = useQuery(["cand-count", id], () => api.candidates({ campaign_id: id }), { enabled: !!id, interval: 6000 });
  const checklist = useQuery(["checklist", id, camp.data?.updated_at], () => api.checklist(id), { enabled: !!id });

  if (!id) return <ErrorBox message="No campaign selected." />;
  if (camp.loading && !camp.data) return <Loading />;
  if (camp.error && !camp.data) return <ErrorBox message={camp.error} onRetry={camp.refetch} />;
  const c = camp.data!;
  const vids = videos.data ?? [];
  const pendingCands = cands.data?.filter((x) => x.status !== "generated" && x.status !== "rejected").length ?? 0; // open moments still to review/generate
  const steps = [
    ["Import", vids.length > 0], ["Analyze", vids.some((v) => v.analysis_status === "done")], ["Select", (cands.data?.some((x) => x.status === "approved" || x.status === "generated")) ?? false],
    ["Generate", c.clip_count > 0], ["Review", c.approved_count > 0], ["Export", c.exported_count > 0],
  ] as const;
  const firstOpen = steps.findIndex(([, d]) => !d);

  return (
    <div>
      <div className="mb-4 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2"><h1 className="truncate text-lg font-semibold tracking-tight">{c.name}</h1><Badge tone={c.status === "active" ? "good" : "neutral"}>{c.status}</Badge></div>
          <p className="mt-0.5 text-[13px] text-muted">{c.creator || "No creator"} · {c.aspect_ratio} · {c.min_duration}–{c.max_duration}s · target {c.target_clips} clips{c.hashtags.length ? ` · ${c.hashtags.join(" ")}` : ""}{c.mentions.length ? ` · ${c.mentions.join(" ")}` : ""}</p>
        </div>
        <div className="flex items-center gap-3">
          <Autopilot campaign={c} videos={vids} onStarted={() => { videos.refetch(); camp.refetch(); cands.refetch(); }} />
          <div className="flex items-center gap-1.5">
          {steps.map(([label, done], i) => (
            <div key={label} className="flex items-center gap-1.5 text-[11px]">
              <span className={cn("flex h-4 w-4 items-center justify-center rounded-full border text-[9px] tabular", done ? "border-accent bg-accent text-black" : i === firstOpen ? "border-accent text-accent" : "border-line2 text-muted")}>{i + 1}</span>
              <span className={done ? "text-fg" : i === firstOpen ? "text-accent" : "text-muted"}>{label}</span>{i < steps.length - 1 && <span className="mx-0.5 h-px w-3 bg-line2" />}
            </div>
          ))}
          </div>
        </div>
      </div>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "sources", label: "Sources", count: vids.length }, { id: "moments", label: "Moments", count: pendingCands }, { id: "clips", label: "Clips", count: c.clip_count },
        { id: "exports", label: "Exports" }, { id: "settings", label: "Settings" }]} />
      <div className="pt-4">
        {tab === "sources" && <Sources campaign={c} videos={vids} refetch={() => { videos.refetch(); camp.refetch(); cands.refetch(); }} goMoments={() => setTab("moments")} />}
        {tab === "moments" && <Moments campaign={c} videos={vids} goClips={() => { setTab("clips"); camp.refetch(); }} />}
        {tab === "clips" && <ClipLibrary campaignId={c.id} />}
        {tab === "exports" && <ExportsTab campaign={c} />}
        {tab === "settings" && (
          <div className="grid max-w-3xl gap-4">
            <Card className="p-4">
              <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-medium">Campaign rules</h2><Button size="sm" onClick={() => setEdit(true)}><Pencil className="h-3.5 w-3.5" />Edit</Button></div>
              <dl className="grid grid-cols-[160px_1fr] gap-y-2 text-[13px]">
                {([["Description", c.description || "—"], ["Allowed source", c.allowed_source || "—"], ["Hashtags", c.hashtags.join(" ") || "—"], ["Mentions", c.mentions.join(" ") || "—"],
                  ["Duration", `${c.min_duration}–${c.max_duration}s (preferred ${c.preferred_duration}s)`], ["Aspect ratio", c.aspect_ratio]] as const).map(([k, v]) => (<div key={k} className="contents"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>))}
              </dl>
            </Card>
            <Card className="p-4">
              <h2 className="mb-1 text-sm font-medium">Manual checklist</h2>
              <p className="mb-2 text-xs text-muted">Free-text requirements can't be verified by software. Each clip gets these as tick-boxes in its editor; a clip is only shown as verified when every item is confirmed.</p>
              {checklist.data?.length ? <ul className="space-y-1 text-[13px]">{checklist.data.map((x) => <li key={x.id} className="flex gap-2"><span className="text-muted">•</span>{x.label}</li>)}</ul> : <p className="text-[13px] text-muted">No free-text requirements. Add some in Edit.</p>}
            </Card>
            <Card className="border-[#522121] p-4">
              <h2 className="mb-1 text-sm font-medium text-danger">Delete campaign</h2>
              <p className="mb-3 text-xs text-muted">Removes its source videos, clips and exports from disk. This cannot be undone.</p>
              <Button variant="danger" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" />Delete campaign…</Button>
            </Card>
          </div>
        )}
      </div>
      <CampaignForm open={edit} onOpenChange={setEdit} campaign={c} onSaved={() => camp.refetch()} />
      <Modal open={del} onOpenChange={setDel} title="Delete this campaign?" description={`Type “${c.name}” to confirm.`}
        footer={<><Button onClick={() => setDel(false)}>Cancel</Button><Button variant="danger" disabled={typed !== c.name} loading={busy} onClick={async () => { if (await run(async () => { await api.deleteCampaign(c.id); return true; }, "Campaign deleted")) router.push("/campaigns/"); }}>Delete forever</Button></>}>
        <Input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={c.name} />
      </Modal>
    </div>
  );
}
export default function Page() { return <Suspense fallback={<Loading />}><Inner /></Suspense>; }
