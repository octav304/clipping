/* Bridge to the Windows desktop shell (Electron preload). Absent in a normal browser, so every caller must fall back to the web behaviour. */
export interface DesktopBridge {
  version: string;
  pickVideos(): Promise<string[]>;
  pickFolder(): Promise<string | null>;
  pathForFile(f: File): string;
  openPath(p: string): Promise<string>;
  showInFolder(p: string): void;
  saveDiagnostics(): Promise<string | null>;
  notify(title: string, body: string): void;
}
declare global { interface Window { clipfactory?: DesktopBridge } }
export const desktop = (): DesktopBridge | undefined => (typeof window !== "undefined" ? window.clipfactory : undefined);
