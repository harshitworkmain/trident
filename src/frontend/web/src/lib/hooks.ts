import { useCallback, useEffect, useRef, useState, type DependencyList, type Dispatch, type SetStateAction } from 'react';
import { ApiError } from '../api/client';

/** The current time, refreshed every `everyMs`, for "x ago" labels. */
export function useNow(everyMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(id);
  }, [everyMs]);
  return now;
}

export interface AsyncState<T> {
  data: T | undefined;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
  setData: (v: T) => void;
}

/** Runs `fn` on mount and whenever `deps` change. Data stays visible while it reloads; late answers are dropped. */
export function useAsync<T>(fn: () => Promise<T>, deps: DependencyList): AsyncState<T> {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const run = useRef(0);
  const latest = useRef(fn);
  latest.current = fn;

  const reload = useCallback(() => {
    const id = ++run.current;
    setLoading(true);
    latest.current().then(
      (v) => { if (id === run.current) { setData(v); setError(null); setLoading(false); } },
      (e: unknown) => { if (id === run.current) { setError(e instanceof ApiError ? e : new ApiError(0, 'client', e instanceof Error ? e.message : String(e), null)); setLoading(false); } },
    );
  }, []);

  useEffect(() => {
    reload();
    return () => { run.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}

/** Single-key shortcuts; ignored while typing, with a modifier held, or while a dialog is open. */
export function useHotkeys(map: Record<string, () => void>): void {
  const ref = useRef(map);
  ref.current = map;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target instanceof HTMLElement ? e.target : null;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      if (e.key === 'Enter' && t?.closest('a, button')) return; // Enter activates the focused control
      if (document.querySelector('dialog[open], [role="dialog"]')) return;
      const fn = ref.current[e.key];
      if (!fn) return;
      e.preventDefault();
      fn();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}

/** State mirrored to localStorage; still works, unsaved, when storage is blocked. */
export function useLocalStorage<T>(key: string, initial: T): [T, Dispatch<SetStateAction<T>>, () => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return initial;
      const saved = JSON.parse(raw) as T;
      const isObj = (x: unknown): x is object => !!x && typeof x === 'object' && !Array.isArray(x);
      // Fields added since the draft was saved get their defaults.
      return isObj(initial) && isObj(saved) ? { ...initial, ...saved } : saved;
    } catch { return initial; }
  });
  const empty = useRef(initial);
  useEffect(() => {
    try {
      if (value === empty.current) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
    } catch { /* storage blocked or full */ }
  }, [key, value]);
  const clear = useCallback(() => setValue(empty.current), []);
  return [value, setValue, clear];
}
