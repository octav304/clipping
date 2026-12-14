"use client";
import { Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { ExportDialog } from "@/components/export-dialog";
import { Badge, Button, Card, Empty, Progress, useAction } from "@/components/ui";
import { api, url, type Campaign } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { fmtBytes, fmtDate } from "@/lib/utils";

export function ExportsTab({ campaign }: { campaign: Campaign }) {
  const ex = useQuery(["exports", campaign.id], () => api.campaignExports(campaign.id), { interval: (d) => (d?.some((e) => e.status === "queued" || e.status === "running") ? 1500 : false) });
  const clips = useQuery(["clips-all", campaign.id], () => api.clips({ campaign_id: campaign.id }));
  const [dlg, setDlg] = useState<null | "all" | "approved">(null);
  const { run } = useAction();
  const ready = clips.data?.filter((c) => c.status === "ready") ?? [];
  const approved = ready.filter((c) => c.approval === "approved");
  const list = ex.data ?? [];
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div><div className="text-sm font-medium">Export this campaign</div><div className="text-xs text-muted">{ready.length} rendered · {approved.length} approved · files named <code>{campaign.name.toLowerCase().replace(/[^a-z0-9]+/g, "")}_{(campaign.creator || "creator").toLowerCase().replace(/[^a-z0-9]+/g, "")}_clip_001.mp4</code></div></div>
        <div className="flex gap-2">
          <Button disabled={approved.length === 0} variant="primary" onClick={() => setDlg("approved")}><Download className="h-4 w-4" />Export approved ({approved.length})</Button>
          <Button disabled={ready.length === 0} onClick={() => setDlg("all")}>Export all rendered ({ready.length})</Button>
        </div>
      </Card>
      {list.length === 0 ? <Empty title="No exports yet" body="Approve clips in the Clips tab, then export them as a ZIP with consistent filenames." /> : (
        <Card className="divide-y divide-line">
          {list.map((e) => (
            <div key={e.id} className="flex items-center gap-4 px-4 py-3">
              <div className="min-w-0 flex-1"><div className="truncate text-[13px] font-medium">{e.filename || `Export #${e.id}`}</div>
                <div className="text-xs text-muted">{e.clip_ids.length} clip(s) · {fmtBytes(e.size_bytes)} · {fmtDate(e.created_at)}{Object.keys(e.settings).length ? ` · ${Object.entries(e.settings).map(([k, v]) => `${k} ${v}`).join(", ")}` : ""}</div>
                {(e.status === "running" || e.status === "queued") && <Progress value={e.progress} className="mt-1.5 max-w-xs" />}
                {e.status === "failed" && <div className="mt-1 text-xs text-danger">{e.error}</div>}</div>
              <Badge tone={e.status === "ready" ? "good" : e.status === "failed" ? "bad" : "info"}>{e.status}</Badge>
              {e.download_url && <a href={url(e.download_url)} download><Button size="sm" variant="primary"><Download className="h-3.5 w-3.5" />Download</Button></a>}
              <Button size="icon" variant="ghost" aria-label="Delete export" onClick={() => run(async () => { await api.deleteExport(e.id); ex.refetch(); })}><Trash2 className="h-4 w-4" /></Button>
            </div>
          ))}
        </Card>
      )}
      <ExportDialog open={!!dlg} onOpenChange={(o) => !o && setDlg(null)} target={{ campaign_id: campaign.id, only_approved: dlg === "approved" }} clips={dlg === "approved" ? approved : ready} onDone={() => { ex.refetch(); clips.refetch(); }} />
    </div>
  );
}
