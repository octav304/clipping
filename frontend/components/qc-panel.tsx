"use client";
import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import type { Clip } from "@/lib/api";
import { Badge } from "./ui";

/** Small status chip for lists. Shows nothing for clips that were rendered before checks existed. */
export function QcBadge({ qc }: { qc: Clip["qc"] }) {
  if (!qc) return null;
  if (qc.error) return <Badge tone="neutral" title={qc.error}>QC unavailable</Badge>;
  if (qc.errors > 0) return <Badge tone="bad" title="Technical check found a problem">Tech ✗ {qc.errors}</Badge>;
  if (qc.warnings > 0) return <Badge tone="warn" title="Technical check found something to look at">Tech ⚠ {qc.warnings}</Badge>;
  return <Badge tone="good" title="Technical checks passed">Tech ✓</Badge>;
}

const ICON = { ok: <CheckCircle2 className="h-4 w-4 text-accent" />, warn: <AlertTriangle className="h-4 w-4 text-warn" />, error: <XCircle className="h-4 w-4 text-danger" /> };

/** Result of the automatic checks run on the rendered file (loudness, black frames, frozen video, silence, length, audio track). */
export function QcPanel({ clip }: { clip: Clip }) {
  const qc = clip.qc;
  return (
    <div className="rounded-lg border border-line bg-[#0e0e10] p-3">
      <div className="mb-2 flex items-center justify-between"><span className="text-[13px] font-medium">Technical quality check</span><QcBadge qc={qc} /></div>
      {clip.status !== "ready" && <p className="text-xs text-muted">Checks run automatically after each render.</p>}
      {clip.status === "ready" && !qc && <p className="text-xs text-muted">This clip was rendered before automatic checks existed. Press <b>Save &amp; re-render</b> to check it.</p>}
      {qc?.error && <p className="text-xs text-warn">The check could not run: {qc.error}</p>}
      {qc && !qc.error && (
        <>
          <ul className="space-y-1.5">
            {qc.issues.map((i) => (
              <li key={i.id} className="flex items-start gap-2 text-[13px]"><span className="mt-0.5">{ICON[i.severity]}</span>
                <div><div>{i.label}</div>{i.detail && <div className="text-xs text-muted">{i.detail}</div>}</div></li>
            ))}
          </ul>
          {qc.metrics && (
            <div className="mt-3 grid grid-cols-3 gap-2 border-t border-line pt-2 text-[11px] text-muted tabular">
              <div>Loudness<div className="text-[13px] text-fg">{qc.metrics.lufs ?? "–"} LUFS</div></div>
              <div>True peak<div className="text-[13px] text-fg">{qc.metrics.true_peak ?? "–"} dBTP</div></div>
              <div>Silence<div className="text-[13px] text-fg">{Math.round(qc.metrics.silence_ratio * 100)}%</div></div>
            </div>
          )}
          <p className="mt-2 text-[11px] text-[#6b6b73]">Automatic checks look for technical faults only. They cannot judge content, and platform rules are not checked.</p>
        </>
      )}
    </div>
  );
}
