import type { Metadata } from "next";
import "./globals.css";
import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "Clip Factory", description: "Turn long videos into batches of short clips" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en"><body><Shell>{children}</Shell></body></html>
  );
}
