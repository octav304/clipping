"use client";
import { Play } from "lucide-react";
import Link from "next/link";
import { url, type Clip } from "@/lib/api";
import { cn, fmtTime } from "@/lib/utils";
import { QcBadge } from "./qc-panel";
import { ApprovalBadge, ClipStatusBadge, ComplianceBadge, ScoreBadge } from "./status";
import { Badge, Checkbox, Modal, Progress } from "./ui";

export function ClipCard({ clip, selected, onSelect, onPreview, showCampaign = true }: { clip: Clip; selected: boolean; onSelect: (shift: boolean) => void; onPreview: () => void; showCampaign?: boolean }) {
  const working = clip.status === "queued" || clip.status === "rendering";
  return (
    <div className={cn("group overflow-hidden rounded-lg border bg-panel transition-colors", selected ? "border-accent" : "border-line hover:border-line2")}>
      <div className="relative aspect-[9/16] bg-black">
        {clip.thumbnail_url ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={url(clip.thumbnail_url)} alt="" className="h-full w-full object-cover" loading="lazy" />
          : <div className="flex h-full items-center justify-center text-xs text-muted">{working ? "Rendering…" : clip.status === "failed" ? "Render failed" : "No preview"}</div>}
        <Link href={`/clip/?id=${clip.id}`} className="absolute inset-0" aria-label={`Open clip ${clip.title}`} />
        <div className="absolute left-2 top-2 rounded bg-black/60 p-1 backdrop-blur"><Checkbox checked={selected} onChange={(_, shift) => onSelect(shift)} /></div>
        {clip.score > 0 && <div className="absolute right-2 top-2"><ScoreBadge score={clip.score} className="bg-black/70" /></div>}
        <div className="absolute bottom-2 left-2 rounded bg-black/70 px-1.5 py-0.5 text-[11px] tabular">{fmtTime(clip.out_duration ?? clip.duration, 1)}</div>
        {clip.video_url && <button onClick={onPreview} aria-label="Quick preview" className="absolute bottom-2 right-2 flex h-7 w-7 items-center justify-center rounded-full bg-black/70 opacity-0 transition-opacity hover:bg-accent hover:text-black group-hover:opacity-100"><Play className="h-3.5 w-3.5" fill="currentColor" /></button>}
        {working && <div className="absolute inset-x-0 bottom-0"><Progress value={clip.progress ?? 0} className="rounded-none" /></div>}
      </div>
      <div className="space-y-1.5 p-2.5">
        <Link href={`/clip/?id=${clip.id}`} className="line-clamp-2 min-h-[2.5em] text-[13px] font-medium leading-tight hover:underline">{clip.title || "Untitled clip"}</Link>
        <div className="truncate text-[11px] text-muted">#{String(clip.number).padStart(3, "0")}{showCampaign && clip.campaign_name ? ` · ${clip.campaign_name}` : ""} · {clip.source_name}</div>
        <div className="flex flex-wrap gap-1">
          <ClipStatusBadge clip={clip} />
          <ApprovalBadge value={clip.approval} />
          {clip.export_status === "exported" && <Badge tone="info">Exported</Badge>}
          {clip.status === "ready" && <ComplianceBadge c={clip.compliance} compact />}
          {clip.status === "ready" && (clip.qc?.errors || clip.qc?.warnings) ? <QcBadge qc={clip.qc} /> : null}
        </div>
      </div>
    </div>
  );
}

export function PreviewModal({ clip, onClose }: { clip: Clip | null; onClose: () => void }) {
  return (
    <Modal open={!!clip} onOpenChange={(o) => !o && onClose()} title={clip?.title ?? ""} description={clip ? `${clip.filename} · ${fmtTime(clip.out_duration, 1)}` : undefined}>
      {clip?.video_url && <video key={clip.video_url} src={url(clip.video_url)} controls autoPlay className="mx-auto max-h-[68vh] rounded-md" />}
    </Modal>
  );
}
