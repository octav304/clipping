"use client";
import { BarChart3, FolderKanban, Film, Layers, ListChecks, Settings, Scissors } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";
import { useQuery } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { ToastProvider } from "./ui";

const NAV = [
  { href: "/", label: "Dashboard", icon: BarChart3 },
  { href: "/campaigns/", label: "Campaigns", icon: FolderKanban },
  { href: "/library/", label: "Clip library", icon: Film },
  { href: "/presets/", label: "Presets", icon: Layers },
  { href: "/queue/", label: "Queue", icon: ListChecks },
  { href: "/settings/", label: "Settings", icon: Settings },
];

export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname() || "/";
  const active = useQuery(["nav-active"], () => api.jobs({ status: "queued,running", limit: 200 }), { interval: 3000 });
  const sys = useQuery(["nav-sys"], () => api.system(), { interval: 60000 });
  const n = active.data?.length ?? 0;
  const problems: string[] = [];
  if (sys.data && !(sys.data.ffmpeg.ffmpeg && sys.data.ffmpeg.ffprobe)) problems.push("FFmpeg missing");
  if (sys.data && !sys.data.llm.active) problems.push("No LLM configured");
  const isActive = (href: string) => (href === "/" ? path === "/" : path.startsWith(href.replace(/\/$/, "")) || (href === "/campaigns/" && path.startsWith("/campaign")) || (href === "/library/" && path.startsWith("/clip")));
  return (
    <ToastProvider>
      <div className="flex min-h-screen">
        <aside className="sticky top-0 flex h-screen w-[208px] shrink-0 flex-col border-r border-line bg-[#09090a] px-3 py-4">
          <Link href="/" className="mb-6 flex items-center gap-2 px-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent text-black"><Scissors className="h-4 w-4" strokeWidth={2.5} /></span>
            <span className="text-[15px] font-semibold tracking-tight">Clip Factory</span>
          </Link>
          <nav className="flex flex-col gap-0.5">
            {NAV.map(({ href, label, icon: Icon }) => (
              <Link key={href} href={href} className={cn("flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] transition-colors",
                isActive(href) ? "bg-panel2 text-fg" : "text-muted hover:bg-[#131316] hover:text-fg")}>
                <Icon className="h-4 w-4" />{label}
                {href === "/queue/" && n > 0 && <span className="ml-auto rounded-full bg-accent px-1.5 text-[10px] font-medium text-black tabular">{n}</span>}
              </Link>
            ))}
          </nav>
          <div className="mt-auto space-y-1.5 px-1">
            {problems.map((p) => (
              <Link key={p} href="/settings/" className="block rounded-md border border-[#52411c] bg-[#221b0d] px-2 py-1.5 text-[11px] text-warn hover:bg-[#2a2111]">{p} — fix in Settings</Link>
            ))}
          </div>
        </aside>
        <main className="min-w-0 flex-1 px-8 py-6">{children}</main>
      </div>
    </ToastProvider>
  );
}
