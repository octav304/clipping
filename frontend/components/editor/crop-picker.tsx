"use client";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui";
import type { EditSettings } from "@/lib/api";
import { clamp } from "@/lib/utils";

/** Source frame at the clip start with a draggable crop window. Writes layout.manual.* (0..1 of source width). */
export function CropPicker({ src, at, srcW, srcH, aspect, mode, manual, onChange }: {
  src: string; at: number; srcW: number; srcH: number; aspect: string; mode: EditSettings["layout"]["mode"];
  manual: EditSettings["layout"]["manual"]; onChange: (m: Partial<EditSettings["layout"]["manual"]>) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const vid = useRef<HTMLVideoElement>(null);
  const [aw, ah] = aspect.split(":").map(Number);
  const targetAr = aw / ah;
  const split = mode === "split";
  // width of the crop window as a fraction of the source width (full height crop)
  const frac = clamp(split ? Math.min(0.45, ((srcH * (1080 - 86) / ((1920 - 3 * 43) / 2)) / srcW) * 0.9) : (srcH * targetAr) / srcW, 0.08, 1);
  useEffect(() => { if (vid.current) vid.current.currentTime = at; }, [at, src]);
  const startDrag = (key: "center_x" | "left_x" | "right_x") => (e: React.PointerEvent) => {
    e.preventDefault();
    const el = e.currentTarget as HTMLElement; el.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => { const r = box.current!.getBoundingClientRect(); onChange({ [key]: +clamp((ev.clientX - r.left) / r.width, frac / 2, 1 - frac / 2).toFixed(3) }); };
    const up = () => { el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); };
    el.addEventListener("pointermove", move); el.addEventListener("pointerup", up);
  };
  const win = (key: "center_x" | "left_x" | "right_x", label: string, fallback: number) => {
    const v = manual[key];
    const c = v ?? fallback;
    return (
      <div key={key} onPointerDown={startDrag(key)} className={`absolute inset-y-0 cursor-ew-resize border-2 ${v == null ? "border-dashed border-white/50 bg-white/5" : "border-accent bg-accent/10"}`}
        style={{ left: `${(c - frac / 2) * 100}%`, width: `${frac * 100}%` }}>
        <span className="absolute left-1 top-1 rounded bg-black/70 px-1 text-[10px]">{label}{v == null ? " (auto)" : ""}</span>
      </div>
    );
  };
  return (
    <div className="space-y-2">
      <div ref={box} className="relative select-none overflow-hidden rounded-md" style={{ aspectRatio: `${srcW}/${srcH}` }}>
        <video ref={vid} src={src} muted preload="auto" className="h-full w-full object-cover" onLoadedMetadata={(e) => { e.currentTarget.currentTime = at; }} />
        {mode === "blur" ? <div className="absolute inset-0 flex items-center justify-center bg-black/55 text-xs text-muted">Blurred-background layout shows the whole frame — no crop needed.</div> :
          split ? <>{win("left_x", "Top person", 0.3)}{win("right_x", "Bottom person", 0.7)}</> : win("center_x", "Crop", 0.5)}
      </div>
      <div className="flex items-center justify-between text-xs text-muted">
        <span>Drag the window over the speaker. Dashed = chosen automatically from face tracking.</span>
        <Button size="sm" variant="ghost" onClick={() => onChange({ center_x: null, left_x: null, right_x: null })}>Reset to auto</Button>
      </div>
    </div>
  );
}
