import { api, ApiError } from '../../api/client';
import type { OpenResponse, OpenSample } from '../../api/types';

/**
 * Sends readings to POST /telemetry/open. The server stores one frame per 1.5 s step and drops repeats, so
 * only finished steps are sent, each exactly once. Readings wait in memory while the connection is down;
 * an SOS also survives a reload.
 */

const STEP_MS = 1500;
const EVERY_MS = 3000;
const MAX_STEPS = 150;          // per request; the server takes 200
const KEEP = 20_000;            // samples; about 3 hours of heart rate with beat intervals
const SOS_KEY = 'trident.connect.sos';

export interface PendingSos { press_id: number; at: number; cancelled: boolean; sent: boolean; reference?: string }
export interface UplinkStatus {
  /** ok, waiting (no connection, will retry), or refused (the key is no longer valid). */
  state: 'idle' | 'ok' | 'waiting' | 'refused';
  queued: number;
  lastSentAt: number | null;
  reply: OpenResponse | null;
  sos: PendingSos | null;
}

function loadSos(): PendingSos | null {
  try {
    const sos: PendingSos | null = JSON.parse(localStorage.getItem(SOS_KEY) ?? 'null');
    // An old, delivered SOS must not stand in the way of a new one.
    return sos && sos.sent && Date.now() - sos.at > 12 * 3600_000 ? null : sos;
  } catch { return null; }
}

export class Uplink {
  device: Record<string, unknown> = {};
  status: UplinkStatus = { state: 'idle', queued: 0, lastSentAt: null, reply: null, sos: loadSos() };
  private queue: OpenSample[] = [];
  private session = crypto.randomUUID().slice(0, 32);
  private busy = false;
  private again = false;
  private failures = 0;
  private timer: number | undefined;
  private stopped = false;

  /** Server clock minus this device's clock, in ms. */
  private clockOffset = 0;

  constructor(private key: string, private onChange: (s: UplinkStatus) => void) {
    window.addEventListener('online', this.flushNow);
    this.schedule(0);
  }

  stop() {
    this.stopped = true;
    window.clearTimeout(this.timer);
    window.removeEventListener('online', this.flushNow);
  }

  add(sample: Omit<OpenSample, 't'>) {
    this.queue.push({ ...sample, t: Date.now() + this.clockOffset } as OpenSample);
    if (this.queue.length > KEEP) this.queue.splice(0, this.queue.length - KEEP);
  }

  setClock(offset: number) {
    // Small differences are left alone: moving the clock back would repeat steps that were already sent.
    if (Math.abs(offset - this.clockOffset) < 2000) return;
    this.queue = this.queue.map((s) => ({ ...s, t: s.t + offset - this.clockOffset }));
    this.clockOffset = offset;
  }

  refuse() { this.stop(); this.status = { ...this.status, state: 'refused' }; this.onChange(this.status); }

  sendSos() {
    this.setSos({ press_id: Math.floor(Date.now() / 1000), at: Date.now(), cancelled: false, sent: false });
    this.flushNow();
  }

  cancelSos() {
    if (!this.status.sos) return;
    this.setSos({ ...this.status.sos, cancelled: true, sent: false });
    this.flushNow();
  }

  clearSos() { this.setSos(null); }

  private setSos(sos: PendingSos | null) {
    try {
      if (sos) localStorage.setItem(SOS_KEY, JSON.stringify(sos)); else localStorage.removeItem(SOS_KEY);
    } catch { /* storage blocked: kept in memory */ }
    this.update({ sos });
  }

  private update(p: Partial<UplinkStatus>) {
    this.status = { ...this.status, ...p, queued: this.queue.length };
    if (!this.stopped) this.onChange(this.status);
  }

  private flushNow = () => { this.failures = 0; if (this.busy) this.again = true; else this.schedule(0); };

  private schedule(ms: number) {
    window.clearTimeout(this.timer);
    if (!this.stopped) this.timer = window.setTimeout(() => void this.flush(), ms);
  }

  /** The newest finished steps: after an outage the present matters first, the backlog follows. */
  private takeBatch() {
    const open = Math.floor((Date.now() + this.clockOffset) / STEP_MS);
    const steps = new Set<number>();
    for (let i = this.queue.length - 1; i >= 0 && steps.size < MAX_STEPS; i--) {
      const q = Math.floor(this.queue[i].t / STEP_MS);
      if (q < open) steps.add(q);
    }
    const batch: OpenSample[] = [];
    this.queue = this.queue.filter((s) => { if (!steps.has(Math.floor(s.t / STEP_MS))) return true; batch.push(s); return false; });
    return batch;
  }

  private async flush() {
    this.busy = true;
    this.again = false;
    const batch = this.takeBatch();
    const { sos } = this.status;
    const sendSos = sos && !sos.sent ? sos : null;
    if (batch.length || sendSos) {
      try {
        const reply = await api.sendReadings(this.key, {
          format: 'trident.open/1', session_id: this.session, device: this.device, samples: batch,
          ...(sendSos ? { sos: { press_id: sendSos.press_id, ...(sendSos.cancelled ? { cancelled: true } : { active: true }) } } : {}),
        });
        this.failures = 0;
        if (sendSos && this.status.sos === sendSos) this.setSos({ ...sendSos, sent: true, reference: reply.sos?.reference_id });
        this.update({ state: 'ok', lastSentAt: Date.now(), reply });
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0;
        const refused = status === 401 || status === 403;
        // A batch the server cannot read would fail forever; anything else is worth another try.
        if (refused || status === 0 || status === 408 || status === 429 || status >= 500) this.queue = [...batch, ...this.queue];
        this.failures += 1;
        this.update({ state: refused ? 'refused' : 'waiting' });
        if (refused) this.stop();
      }
    }
    this.busy = false;
    this.schedule(this.again ? 0 : this.failures ? Math.min(EVERY_MS * 2 ** (this.failures - 1), 30_000) : EVERY_MS);
  }
}
