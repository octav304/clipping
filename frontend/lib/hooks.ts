"use client";
import { useCallback, useEffect, useRef, useState } from "react";

export interface QueryState<T> { data: T | undefined; error: string | null; loading: boolean; refetch: () => Promise<void>; setData: (d: T | undefined) => void }

/**
 * Tiny data hook. `interval` may be a number (ms), or a function of the latest data returning ms | false,
 * so polling only runs while something is actually in progress.
 */
export function useQuery<T>(key: unknown[], fetcher: () => Promise<T>, opts: { interval?: number | false | ((d: T | undefined) => number | false); enabled?: boolean } = {}): QueryState<T> {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  const dataRef = useRef<T | undefined>(undefined);
  const enabled = opts.enabled ?? true;
  const keyStr = JSON.stringify(key);
  const alive = useRef(true);
  const seq = useRef(0);

  const run = useCallback(async () => {
    const my = ++seq.current;
    try {
      const d = await fetchRef.current();
      if (!alive.current || my !== seq.current) return;
      dataRef.current = d; setData(d); setError(null);
    } catch (e) {
      if (!alive.current || my !== seq.current) return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (alive.current && my === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    if (!enabled) { setLoading(false); return; }
    setLoading(true); dataRef.current = undefined; setData(undefined);
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keyStr, enabled]);

  const intervalOpt = opts.interval;
  useEffect(() => {
    if (!enabled || !intervalOpt) return;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const tick = () => {
      const ms = typeof intervalOpt === "function" ? intervalOpt(dataRef.current) : intervalOpt;
      if (stopped) return;
      timer = setTimeout(async () => { if (typeof document === "undefined" || !document.hidden) await run(); tick(); }, ms === false ? 2500 : ms);
    };
    tick();
    return () => { stopped = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, keyStr, typeof intervalOpt === "function" ? "fn" : intervalOpt]);

  const set = useCallback((d: T | undefined) => { dataRef.current = d; setData(d); }, []);
  return { data, error, loading, refetch: run, setData: set };
}

/** Track shift-click range selection over an ordered id list. */
export function useSelection(order: number[]) {
  const [sel, setSel] = useState<Set<number>>(new Set());
  const last = useRef<number | null>(null);
  const toggle = useCallback((id: number, shift = false) => {
    setSel((prev) => {
      const next = new Set(prev);
      if (shift && last.current != null) {
        const a = order.indexOf(last.current), b = order.indexOf(id);
        if (a >= 0 && b >= 0) { const [lo, hi] = a < b ? [a, b] : [b, a]; const on = !prev.has(id); for (let i = lo; i <= hi; i++) on ? next.add(order[i]) : next.delete(order[i]); return next; }
      }
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
    last.current = id;
  }, [order]);
  const clear = useCallback(() => setSel(new Set()), []);
  const setAll = useCallback((ids: number[]) => setSel(new Set(ids)), []);
  // drop ids that vanished
  useEffect(() => { setSel((p) => { const s = new Set(order); const n = new Set([...p].filter((x) => s.has(x))); return n.size === p.size ? p : n; }); }, [order]);
  return { sel, toggle, clear, setAll };
}

export function useLocalState<T>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(initial);
  useEffect(() => { try { const s = localStorage.getItem(key); if (s) setV(JSON.parse(s)); } catch { /* ignore */ } }, [key]);
  const set = useCallback((n: T) => { setV(n); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* ignore */ } }, [key]);
  return [v, set];
}
