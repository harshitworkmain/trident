type TimeIn = string | number | Date | null | undefined;

const DASH = '—';
const two = (n: number) => String(n).padStart(2, '0');

function toDate(v: TimeIn): Date | null {
  if (v === null || v === undefined || v === '') return null;
  const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function num(v: number | null | undefined, digits = 0): string {
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(digits) : DASH;
}

/** A 0-1 share as a percentage. */
export function pct(v: number | null | undefined, digits = 0): string {
  return typeof v === 'number' && Number.isFinite(v) ? `${(v * 100).toFixed(digits)}%` : DASH;
}

export function hhmm(v: TimeIn): string {
  const d = toDate(v);
  return d ? `${two(d.getHours())}:${two(d.getMinutes())}` : DASH;
}

export function hhmmss(v: TimeIn): string {
  const d = toDate(v);
  return d ? `${hhmm(d)}:${two(d.getSeconds())}` : DASH;
}

export function dayHhmm(v: TimeIn): string {
  const d = toDate(v);
  return d ? `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} ${hhmm(d)}` : DASH;
}

/** Elapsed time as "12s", "4m", "3h" or "2d"; callers add "ago". */
export function ago(v: TimeIn, now: number = Date.now()): string {
  const d = toDate(v);
  if (!d) return DASH;
  const s = Math.max(0, Math.floor((now - d.getTime()) / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86_400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86_400)}d`;
}

export function titleCase(s: string | null | undefined): string {
  return (s ?? '').replace(/[-_]+/g, ' ').replace(/\b[a-z]/g, (c) => c.toUpperCase());
}

export function siteName(site: string | { name: string } | null | undefined): string {
  return !site ? '' : typeof site === 'string' ? site : site.name;
}

/** Rough charge of a single LiPo cell: 3.3 V is empty, 4.2 V is full. */
export function batteryPct(volts: number | null | undefined): number | null {
  if (typeof volts !== 'number' || !Number.isFinite(volts)) return null;
  return Math.round(Math.max(0, Math.min(1, (volts - 3.3) / 0.9)) * 100);
}

export function uuid(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  // randomUUID needs a secure context; getRandomValues also works on plain http.
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
