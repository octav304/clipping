"use client";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui";
import type { Word } from "@/lib/api";
import { cn, fmtTime } from "@/lib/utils";

/** Editable caption words. Click the dot to toggle keyword highlight. Timings are kept as-is. */
export function CaptionWords({ words, custom, onChange, onRegenerate }: { words: Word[]; custom: boolean; onChange: (w: Word[]) => void; onRegenerate: () => void }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs text-muted">{words.length} words · {custom ? "edited" : "from transcript"} · click ● to highlight a keyword</span>
        <Button size="sm" variant="ghost" onClick={onRegenerate}><RefreshCw className="h-3 w-3" />Regenerate from transcript</Button>
      </div>
      <div className="max-h-56 overflow-y-auto rounded-md border border-line bg-[#0e0e10] p-2">
        <div className="flex flex-wrap gap-1">
          {words.map((w, i) => (
            <span key={i} className={cn("inline-flex items-center rounded border bg-panel", w.hl ? "border-warn/60" : "border-line2")} title={`${fmtTime(w.s, 2)} – ${fmtTime(w.e, 2)}`}>
              <button type="button" aria-label="Toggle highlight" onClick={() => onChange(words.map((x, j) => (j === i ? { ...x, hl: !x.hl } : x)))} className={cn("px-1 text-[10px]", w.hl ? "text-warn" : "text-[#44444b] hover:text-muted")}>●</button>
              <input value={w.w} size={Math.max(2, w.w.length)} onChange={(e) => onChange(words.map((x, j) => (j === i ? { ...x, w: e.target.value } : x)))} className="bg-transparent py-0.5 pr-1.5 text-xs outline-none" aria-label={`Word ${i + 1}`} />
            </span>
          ))}
          {words.length === 0 && <span className="text-xs text-muted">No transcript words in this range.</span>}
        </div>
      </div>
    </div>
  );
}
