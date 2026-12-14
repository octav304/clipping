"use client";
import { AlertTriangle, CheckCircle2, CircleDashed, Loader2, ShieldAlert, ShieldCheck, ShieldQuestion, XCircle } from "lucide-react";
import type { Clip, Compliance, Job, Stage } from "@/lib/api";
import { Badge, Progress } from "./ui";

export function ScoreBadge({ score, className }: { score: number; className?: string }) {
  const tone = score >= 70 ? "good" : score >= 50 ? "info" : score >= 30 ? "warn" : "neutral";
  return <Badge tone={tone} className={className} title="Internal prioritisation score (0–100), not a performance prediction">{score.toFixed(0)}</Badge>;
}

export function StageChip({ stage, label, error }: { stage: Stage; label: string; error?: string | null }) {
  if (stage === "none") return <Badge className="opacity-60"><CircleDashed className="h-3 w-3" />{label}</Badge>;
  if (stage === "done") return <Badge tone="good"><CheckCircle2 className="h-3 w-3" />{label}</Badge>;
  if (stage === "failed") return <Badge tone="bad" title={error ?? undefined}><XCircle className="h-3 w-3" />{label} failed</Badge>;
  return <Badge tone="info"><Loader2 className="h-3 w-3 animate-spin" />{label}{stage === "queued" ? " queued" : ""}</Badge>;
}

export function ClipStatusBadge({ clip }: { clip: Pick<Clip, "status" | "progress" | "needs_render" | "error"> }) {
  switch (clip.status) {
    case "ready": return clip.needs_render ? <Badge tone="warn">Needs re-render</Badge> : <Badge tone="good">Ready</Badge>;
    case "rendering": return <Badge tone="info"><Loader2 className="h-3 w-3 animate-spin" />Rendering{clip.progress != null ? ` ${Math.round(clip.progress * 100)}%` : ""}</Badge>;
    case "queued": return <Badge tone="info">Queued</Badge>;
    case "failed": return <Badge tone="bad" title={clip.error ?? undefined}>Failed</Badge>;
    default: return <Badge>Cancelled</Badge>;
  }
}

export function ApprovalBadge({ value }: { value: Clip["approval"] }) {
  return value === "approved" ? <Badge tone="good">Approved</Badge> : value === "rejected" ? <Badge tone="bad">Rejected</Badge> : <Badge>Pending review</Badge>;
}

/** Never says "compliant" unless every check was verified. */
export function ComplianceBadge({ c, compact }: { c: Compliance | null | undefined; compact?: boolean }) {
  if (!c) return null;
  if (c.status === "pass") return <Badge tone="good" title="All checks verified"><ShieldCheck className="h-3 w-3" />{compact ? "OK" : "Verified"}</Badge>;
  if (c.status === "fail") return <Badge tone="bad" title={c.checks.filter((x) => x.status === "fail").map((x) => x.label).join("\n")}><ShieldAlert className="h-3 w-3" />{c.failed} failing</Badge>;
  return <Badge tone="warn" title="Some requirements could not be verified automatically"><ShieldQuestion className="h-3 w-3" />{compact ? "Unverified" : "Not fully verified"}</Badge>;
}

export function JobBar({ job }: { job: Pick<Job, "status" | "progress" | "message"> }) {
  return (
    <div className="min-w-0">
      <Progress value={job.status === "running" ? job.progress : job.status === "queued" ? 0 : 1} />
      <div className="mt-1 truncate text-[11px] text-muted">{job.status === "queued" ? "Waiting in queue" : job.message}</div>
    </div>
  );
}

export function WarnLine({ children }: { children: React.ReactNode }) {
  return <div className="flex items-start gap-2 rounded-md border border-[#52411c] bg-[#221b0d] px-3 py-2 text-[13px] text-warn"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><div>{children}</div></div>;
}
