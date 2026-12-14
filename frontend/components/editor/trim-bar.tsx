"use client";
import { useRef } from "react";
import { clamp, fmtTime } from "@/lib/utils";

/** Timeline over the source with draggable start/end handles and a live playhead. */
export function TrimBar({ duration, start, end, playhead, onChange, onSeek }: { duration: number; start: number; end: number; playhead: number; onChange: (s: number, e: number) => void; onSeek: (t: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const winStart = Math.max(0, start - 30), winEnd = Math.min(duration, end + 30);
  const span = Math.max(1, winEnd - winStart);
  const toPct = (t: number) => ((t - winStart) / span) * 100;
  const toTime = (clientX: number) => { const r = ref.current!.getBoundingClientRect(); return winStart + clamp((clientX - r.left) / r.width, 0, 1) * span; };
  const drag = (which: "start" | "end") => (e: React.PointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    const el = e.currentTarget as HTMLElement; el.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => {
      const t = Math.round(toTime(ev.clientX) * 10) / 10;
      if (which === "start") onChange(clamp(t, 0, end - 1), end); else onChange(start, clamp(t, start + 1, duration));
    };
    const up = () => { el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); };
    el.addEventListener("pointermove", move); el.addEventListener("pointerup", up);
  };
  return (
    <div>
      <div ref={ref} className="relative h-12 cursor-pointer select-none rounded-md bg-[#0e0e10] border border-line" onClick={(e) => onSeek(toTime(e.clientX))}>
        <div className="absolute inset-y-0 bg-accent/15 border-x-2 border-accent" style={{ left: `${toPct(start)}%`, width: `${toPct(end) - toPct(start)}%` }} />
        <div role="slider" aria-label="Clip start" aria-valuenow={start} tabIndex={0} onPointerDown={drag("start")} className="absolute inset-y-0 w-3 -translate-x-1/2 cursor-ew-resize rounded bg-accent" style={{ left: `${toPct(start)}%` }} />
        <div role="slider" aria-label="Clip end" aria-valuenow={end} tabIndex={0} onPointerDown={drag("end")} className="absolute inset-y-0 w-3 -translate-x-1/2 cursor-ew-resize rounded bg-accent" style={{ left: `${toPct(end)}%` }} />
        {playhead >= winStart && playhead <= winEnd && <div className="pointer-events-none absolute inset-y-0 w-px bg-white" style={{ left: `${toPct(playhead)}%` }} />}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-muted tabular"><span>{fmtTime(winStart, 0)}</span><span>clip {fmtTime(end - start, 1)}</span><span>{fmtTime(winEnd, 0)}</span></div>
    </div>
  );
}
