"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { Check, Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/* ---------------------------------------------------------------- Button */
type BtnVariant = "primary" | "secondary" | "ghost" | "danger" | "outline";
const variants: Record<BtnVariant, string> = {
  primary: "bg-accent text-black hover:bg-[#52dca0] font-medium",
  secondary: "bg-panel2 text-fg border border-line2 hover:bg-[#1e1e22]",
  outline: "border border-line2 text-fg hover:bg-panel2",
  ghost: "text-muted hover:text-fg hover:bg-panel2",
  danger: "bg-[#3a1717] text-danger border border-[#5a2323] hover:bg-[#4a1c1c]",
};
export function Button({ variant = "secondary", size = "md", loading, className, children, disabled, ...p }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant; size?: "sm" | "md" | "icon"; loading?: boolean }) {
  return (
    <button disabled={disabled || loading}
      className={cn("inline-flex items-center justify-center gap-1.5 rounded-md whitespace-nowrap transition-colors disabled:opacity-45 disabled:pointer-events-none",
        size === "sm" ? "h-7 px-2.5 text-xs" : size === "icon" ? "h-7 w-7" : "h-8 px-3 text-[13px]", variants[variant], className)} {...p}>
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}

/* ----------------------------------------------------------------- Inputs */
const field = "w-full rounded-md border border-line2 bg-[#0e0e10] px-2.5 text-[13px] text-fg placeholder:text-[#5c5c64] focus:border-accent-dim focus:outline-none";
export function Input({ className, ...p }: InputHTMLAttributes<HTMLInputElement>) { return <input className={cn(field, "h-8", className)} {...p} />; }
export function Textarea({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement>) { return <textarea className={cn(field, "py-1.5 min-h-[64px]", className)} {...p} />; }
export function Select({ className, children, ...p }: SelectHTMLAttributes<HTMLSelectElement>) { return <select className={cn(field, "h-8 pr-6", className)} {...p}>{children}</select>; }

export function NumberInput({ value, onChange, min, max, step = 1, className, ...p }:
  { value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; className?: string } & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "min" | "max" | "step">) {
  const [txt, setTxt] = useState(String(value));
  useEffect(() => { if (Number(txt) !== value) setTxt(String(value)); /* eslint-disable-next-line */ }, [value]);
  return <Input {...p} type="number" className={className} value={txt} min={min} max={max} step={step}
    onChange={(e) => { setTxt(e.target.value); const n = parseFloat(e.target.value); if (!isNaN(n)) onChange(n); }}
    onBlur={() => setTxt(String(value))} />;
}

export function Field({ label, hint, children, className }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block", className)}>
      <span className="mb-1 block text-xs text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-[#6b6b73]">{hint}</span>}
    </label>
  );
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label?: ReactNode; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
      className="flex items-center gap-2 text-[13px] text-fg disabled:opacity-50">
      <span className={cn("relative h-4 w-7 rounded-full transition-colors", checked ? "bg-accent" : "bg-[#34343a]")}>
        <span className={cn("absolute top-0.5 h-3 w-3 rounded-full bg-white transition-all", checked ? "left-3.5" : "left-0.5")} />
      </span>
      {label}
    </button>
  );
}

export function Checkbox({ checked, onChange, label, className, indeterminate }: { checked: boolean; onChange: (v: boolean, shift: boolean) => void; label?: ReactNode; className?: string; indeterminate?: boolean }) {
  return (
    <button type="button" role="checkbox" aria-checked={indeterminate ? "mixed" : checked} onClick={(e) => { e.stopPropagation(); onChange(!checked, e.shiftKey); }}
      className={cn("flex items-center gap-2 text-[13px]", className)}>
      <span className={cn("flex h-4 w-4 shrink-0 items-center justify-center rounded border", checked || indeterminate ? "border-accent bg-accent text-black" : "border-[#44444b] bg-[#0e0e10]")}>
        {checked ? <Check className="h-3 w-3" strokeWidth={3} /> : indeterminate ? <span className="h-0.5 w-2 bg-black" /> : null}
      </span>
      {label}
    </button>
  );
}

export function Slider({ value, onChange, min, max, step = 1, suffix = "", label }: { value: number; onChange: (v: number) => void; min: number; max: number; step?: number; suffix?: string; label: string }) {
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-muted"><span>{label}</span><span className="tabular text-fg">{Number.isInteger(step) ? value : value.toFixed(2)}{suffix}</span></div>
      <input type="range" className="w-full" min={min} max={max} step={step} value={value} onChange={(e) => onChange(parseFloat(e.target.value))} />
    </div>
  );
}

export function ColorInput({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <Field label={label}>
      <div className="flex items-center gap-2">
        <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} className="h-8 w-9 cursor-pointer rounded border border-line2 bg-transparent p-0.5" />
        <Input value={value} onChange={(e) => onChange(e.target.value)} className="font-mono" maxLength={7} />
      </div>
    </Field>
  );
}

/* --------------------------------------------------------- Display bits */
type Tone = "neutral" | "good" | "bad" | "warn" | "info";
const tones: Record<Tone, string> = {
  neutral: "bg-[#1b1b1f] text-muted border-line2", good: "bg-[#12291f] text-accent border-[#1d4733]",
  bad: "bg-[#2e1616] text-danger border-[#522121]", warn: "bg-[#2e2412] text-warn border-[#52411c]", info: "bg-[#14233b] text-info border-[#233f6b]",
};
export function Badge({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return <span title={title} className={cn("inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] leading-none whitespace-nowrap", tones[tone], className)}>{children}</span>;
}

export function Progress({ value, className }: { value: number | null | undefined; className?: string }) {
  const v = Math.max(0, Math.min(1, value ?? 0));
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-[#202024]", className)} role="progressbar" aria-valuenow={Math.round(v * 100)}>
      <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${v * 100}%` }} />
    </div>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("rounded-lg border border-line bg-panel", className)}>{children}</div>;
}
export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex items-start justify-between gap-4">
      <div><h1 className="text-lg font-semibold tracking-tight">{title}</h1>{subtitle && <p className="mt-0.5 text-[13px] text-muted">{subtitle}</p>}</div>
      <div className="flex shrink-0 items-center gap-2">{actions}</div>
    </div>
  );
}
export function Empty({ title, body, action, icon }: { title: string; body?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-line2 px-6 py-12 text-center">
      {icon && <div className="mb-3 text-[#55555d]">{icon}</div>}
      <div className="text-sm font-medium">{title}</div>
      {body && <p className="mt-1 max-w-md text-[13px] text-muted">{body}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-lg border border-[#522121] bg-[#241212] px-3 py-2.5 text-[13px] text-danger" role="alert">
      <span className="whitespace-pre-wrap">{message}</span>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}>Retry</Button>}
    </div>
  );
}
export function Spinner({ className }: { className?: string }) { return <Loader2 className={cn("h-4 w-4 animate-spin text-muted", className)} />; }
export function Loading({ label = "Loading…" }: { label?: string }) { return <div className="flex items-center gap-2 py-10 text-[13px] text-muted justify-center"><Spinner />{label}</div>; }

/* ------------------------------------------------------------------ Tabs */
export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode; count?: number }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div className="flex gap-1 border-b border-line" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cn("relative -mb-px px-3 py-2 text-[13px] transition-colors", value === t.id ? "border-b-2 border-accent text-fg" : "border-b-2 border-transparent text-muted hover:text-fg")}>
          {t.label}{t.count != null && <span className="ml-1.5 rounded bg-[#1b1b1f] px-1.5 py-0.5 text-[10px] text-muted tabular">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

/* ----------------------------------------------------------------- Modal */
export function Modal({ open, onOpenChange, title, description, children, footer, wide }:
  { open: boolean; onOpenChange: (o: boolean) => void; title: string; description?: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean | "xl" }) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/70" />
        <Dialog.Content aria-describedby={undefined}
          className={cn("fixed left-1/2 top-1/2 z-50 flex max-h-[88vh] w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-xl border border-line2 bg-panel shadow-2xl",
            wide === "xl" ? "max-w-4xl" : wide ? "max-w-2xl" : "max-w-md")}>
          <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
            <div><Dialog.Title className="text-sm font-semibold">{title}</Dialog.Title>{description && <Dialog.Description className="mt-0.5 text-xs text-muted">{description}</Dialog.Description>}</div>
            <Dialog.Close className="rounded p-1 text-muted hover:bg-panel2 hover:text-fg" aria-label="Close"><X className="h-4 w-4" /></Dialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
          {footer && <div className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/* ----------------------------------------------------------------- Toasts */
type ToastKind = "info" | "success" | "error";
interface ToastItem { id: number; kind: ToastKind; text: string }
const ToastCtx = createContext<{ push: (text: string, kind?: ToastKind) => void }>({ push: () => {} });
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const n = useRef(0);
  const push = useCallback((text: string, kind: ToastKind = "info") => {
    const id = ++n.current;
    setItems((x) => [...x.slice(-3), { id, kind, text }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), kind === "error" ? 9000 : 4000);
  }, []);
  return (
    <ToastCtx.Provider value={{ push }}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[360px] flex-col gap-2" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={cn("pointer-events-auto rounded-lg border px-3 py-2.5 text-[13px] shadow-xl",
            t.kind === "error" ? "border-[#522121] bg-[#241212] text-[#ffb3b1]" : t.kind === "success" ? "border-[#1d4733] bg-[#0f2219] text-[#9ce8c4]" : "border-line2 bg-panel2")}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/** Wrap an async action: shows an error toast with the API's message, returns undefined on failure. */
export function useAction() {
  const { push } = useToast();
  const [busy, setBusy] = useState(false);
  const run = useCallback(async <T,>(fn: () => Promise<T>, ok?: string): Promise<T | undefined> => {
    setBusy(true);
    try { const r = await fn(); if (ok) push(ok, "success"); return r; }
    catch (e) { push(e instanceof Error ? e.message : String(e), "error"); return undefined; }
    finally { setBusy(false); }
  }, [push]);
  return { run, busy };
}

/* ---------------------------------------------------------------- TagInput */
export function TagInput({ value, onChange, prefix, placeholder }: { value: string[]; onChange: (v: string[]) => void; prefix: string; placeholder?: string }) {
  const [txt, setTxt] = useState("");
  const add = () => {
    const parts = txt.split(/[\s,]+/).map((s) => s.replace(/^[#@]+/, "").trim()).filter(Boolean).map((s) => prefix + s);
    if (parts.length) onChange([...new Set([...value, ...parts])]);
    setTxt("");
  };
  return (
    <div className="flex min-h-8 flex-wrap items-center gap-1.5 rounded-md border border-line2 bg-[#0e0e10] p-1.5 focus-within:border-accent-dim">
      {value.map((t) => (
        <span key={t} className="inline-flex items-center gap-1 rounded bg-[#1d1d22] px-1.5 py-0.5 text-xs">{t}
          <button type="button" aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((x) => x !== t))} className="text-muted hover:text-fg"><X className="h-3 w-3" /></button>
        </span>
      ))}
      <input value={txt} onChange={(e) => setTxt(e.target.value)} placeholder={value.length ? "" : placeholder}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === "," || e.key === " ") { e.preventDefault(); add(); } else if (e.key === "Backspace" && !txt && value.length) onChange(value.slice(0, -1)); }}
        onBlur={add} className="min-w-[80px] flex-1 bg-transparent px-1 text-[13px] outline-none" />
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) { return <kbd className="rounded border border-line2 bg-panel2 px-1.5 py-0.5 font-mono text-[10px] text-muted">{children}</kbd>; }
