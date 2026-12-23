import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Bluetooth, HeartPulse, LocateFixed, Siren } from 'lucide-react';
import { api, ApiError } from '../../api/client';
import type { GoogleHealth, OpenDevice } from '../../api/types';
import { ago, num } from '../../lib/format';
import { useNow } from '../../lib/hooks';
import { stateLabel } from '../../lib/states';
import { Button, Chip } from '../../ui/primitives';
import { EmergencyNumbers, PublicFooter, PublicHeader } from '../public/PublicChrome';
import { hasBluetooth, SensorLink, type LinkState, type Reading } from './bluetooth';
import { DEVICE_GUIDES } from './guides';
import { Uplink, type UplinkStatus } from './uplink';

const KEY = 'trident.connect.key';
const GOOGLE_STATE = 'trident.connect.google';
const LOCATION_EVERY_MS = 10_000;

const store = {
  get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string | null) => {
    try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch { /* kept until reload */ }
  },
};

/** The device key from a private link (`/connect#key=tdk_…`) or pasted text. */
function findKey(text: string): string | null {
  return /tdk_[A-Za-z0-9_-]{8,}/.exec(text)?.[0] ?? null;
}

function osName(): string {
  const ua = navigator.userAgent;
  if (/iPhone|iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'iOS';
  return /Android/.test(ua) ? 'Android' : /Windows/.test(ua) ? 'Windows' : /CrOS/.test(ua) ? 'ChromeOS'
    : /Macintosh/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : 'Other';
}

export default function ConnectPage() {
  const [key, setKey] = useState<string | null>(() => findKey(window.location.hash) ?? store.get(KEY));

  useEffect(() => {
    store.set(KEY, key);
    // The key must not stay in the address bar, where it would be shared or saved with the page.
    if (window.location.hash) window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }, [key]);

  return (
    <div className="public public--form">
      <PublicHeader />
      <main id="main" className="track connect">
        <h1>Connect your wearable</h1>
        {key ? <Connected key={key} deviceKey={key} onForget={() => setKey(null)} /> : <KeyForm onKey={setKey} />}
        <Guides />
        <EmergencyNumbers compact />
      </main>
      <PublicFooter />
    </div>
  );
}

function KeyForm({ onKey }: { onKey: (k: string) => void }) {
  const [text, setText] = useState('');
  const found = findKey(text);
  return (
    <>
      <p>Share the heart rate, oxygen level and position from your own watch, band or sensor with the rescue control room, straight from this page.</p>
      <form className="track-form" onSubmit={(e: FormEvent) => { e.preventDefault(); if (found) onKey(found); }}>
        <label className="field">
          <span className="field-label">Private link or key from the control room</span>
          <input className="input input--lg mono" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" placeholder="tdk_…" />
        </label>
        <button className="btn btn--lg btn--primary" type="submit" disabled={!found}>Continue</button>
      </form>
      <p className="field-hint">No link yet? The control room registers your device and gives you one. To ask for rescue you do not need it: <a href="/sos">request help</a>.</p>
    </>
  );
}

type Latest = Partial<Record<'heart_rate' | 'spo2' | 'battery', { value: number; at: number }>>;

function Connected({ deviceKey, onForget }: { deviceKey: string; onForget: () => void }) {
  const [me, setMe] = useState<OpenDevice | null>(null);
  const [status, setStatus] = useState<UplinkStatus | null>(null);
  const uplink = useRef<Uplink | null>(null);

  useEffect(() => {
    const u = new Uplink(deviceKey, setStatus);
    u.device = { app: 'TRIDENT web', os: osName() };
    uplink.current = u;
    setStatus(u.status);
    let timer = 0;
    const load = async () => {
      const sent = Date.now();
      try {
        const d = await api.openDevice(deviceKey);
        u.setClock(d.server_time_ms - (sent + Date.now()) / 2);
        setMe(d);
      } catch (e) {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) u.refuse();
        else timer = window.setTimeout(() => void load(), 10_000);
      }
    };
    void load();
    return () => { window.clearTimeout(timer); u.stop(); };
  }, [deviceKey]);

  if (!status || !uplink.current) return null;
  if (status.state === 'refused') {
    return (
      <div className="banner banner--critical" role="alert">
        <span><strong>This link no longer works.</strong> Ask the control room for a new one.{status.sos && !status.sos.sent && ' Your SOS was not sent: call 112 now.'}</span>
        <Button onClick={onForget}>Enter a new link</Button>
      </div>
    );
  }
  return (
    <>
      <p className="muted">{me ? <>Connected as <strong>{me.label || me.device_id}</strong> <span className="mono">{me.device_id}</span></> : 'Contacting the control room…'}</p>
      <Sos status={status} uplink={uplink.current} />
      <Sensor uplink={uplink.current} status={status} />
      <Location uplink={uplink.current} />
      {me?.google_health.enabled && <Google deviceKey={deviceKey} initial={me.google_health} />}
      <p><button type="button" className="linklike" onClick={() => { uplink.current?.clearSos(); onForget(); }}>Stop sharing and forget this device</button></p>
    </>
  );
}

function Sos({ status, uplink }: { status: UplinkStatus; uplink: Uplink }) {
  const [asking, setAsking] = useState(false);
  const { sos } = status;
  if (sos && !(sos.cancelled && sos.sent)) {
    return (
      <section className="connect-card connect-card--sos" aria-live="assertive">
        {sos.cancelled ? <p className="track-status">Cancelling your SOS…</p> : sos.sent ? (
          <>
            <p className="track-status">The control room has your SOS.</p>
            <p>Reference <span className="mono">{sos.reference}</span>. Stay where you are if it is safe, and keep this page open.</p>
          </>
        ) : (
          <>
            <p className="track-status">Sending your SOS…</p>
            <p>{status.state === 'waiting' ? 'No connection yet. This page keeps trying. If you can call, dial ' : 'If you can call, dial '}<a href="tel:112">112</a>.</p>
          </>
        )}
        {!sos.cancelled && <div><Button onClick={() => uplink.cancelSos()}>I am safe, cancel the SOS</Button></div>}
      </section>
    );
  }
  return (
    <section className="connect-card connect-card--sos">
      {sos && <p role="status">Your SOS was cancelled. The control room may still contact you to check.</p>}
      {asking ? (
        <>
          <p className="track-status">Send an SOS to the rescue control room?</p>
          <div className="row">
            <Button variant="primary" size="lg" icon={<Siren />} onClick={() => { setAsking(false); uplink.sendSos(); }}>Yes, send SOS</Button>
            <Button size="lg" onClick={() => setAsking(false)}>Back</Button>
          </div>
        </>
      ) : <Button variant="danger" size="lg" block icon={<Siren />} onClick={() => setAsking(true)}>SOS</Button>}
    </section>
  );
}

function bluetoothHelp(): string | null {
  if (hasBluetooth()) return null;
  if (!window.isSecureContext) return 'The browser only allows Bluetooth on a secure address. Open this page with https://.';
  return osName() === 'iOS'
    ? 'Safari and Chrome on iPhone and iPad cannot reach Bluetooth sensors. Open this link in the free Bluefy browser, or use an Android phone or a computer with Chrome or Edge.'
    : 'This browser cannot reach Bluetooth sensors. Open this link in Chrome or Edge on Android, Windows, macOS or ChromeOS.';
}

const CHOOSER_ERRORS: Record<string, string> = {
  NotFoundError: '', // the person closed the chooser
  SecurityError: 'The browser blocked Bluetooth for this page. Allow it in the site settings.',
  NotAllowedError: 'Bluetooth was not allowed. Allow it for the browser in the phone or computer settings.',
};

function Sensor({ uplink, status }: { uplink: Uplink; status: UplinkStatus }) {
  const now = useNow(1000);
  const [link, setLink] = useState<{ sensor: SensorLink; state: LinkState } | null>(null);
  const [latest, setLatest] = useState<Latest>({});
  const [error, setError] = useState('');
  const current = useRef<SensorLink | null>(null);
  const help = bluetoothHelp();
  const live = link !== null;

  useEffect(() => () => current.current?.close(), []);
  useWakeLock(live);

  const onReading = useCallback((r: Reading) => {
    uplink.add(r);
    if (r.type !== 'rr_interval' && r.value > 0) setLatest((l) => ({ ...l, [r.type]: { value: r.value, at: Date.now() } }));
  }, [uplink]);

  const connect = async (all: boolean) => {
    setError('');
    try {
      const sensor = await SensorLink.choose(all, onReading, (state) => setLink((l) => (l ? { ...l, state } : l)));
      current.current = sensor;
      setLatest({});
      setLink({ sensor, state: 'connecting' });
      const info = await sensor.open();
      uplink.device = { ...uplink.device, vendor: info.vendor, model: info.model ?? sensor.name, interval_s: 1 };
    } catch (e) {
      setLink(null);
      const { name, message } = e as Error;
      setError(message === 'no-health-service'
        ? 'This device does not share heart rate or oxygen over Bluetooth. Turn on heart-rate sharing on it first (see the list below).'
        : CHOOSER_ERRORS[name] ?? 'Could not connect. Keep the device close, close other apps that use it, and try again.');
    }
  };
  const disconnect = () => { current.current?.close(); current.current = null; setLink(null); };

  const reading = (k: keyof Latest) => (latest[k] && now - latest[k]!.at < (k === 'battery' ? Infinity : 15_000) ? latest[k]!.value : null);
  const checks = status.reply?.checks ?? [];
  return (
    <section className="connect-card" aria-labelledby="sensor-title">
      <h2 id="sensor-title"><HeartPulse aria-hidden="true" />Heart rate and oxygen, live</h2>
      {!link ? (
        <>
          <p>Turn on heart-rate sharing on your watch, band or strap, then connect it here.</p>
          {help ? <div className="banner banner--warning" role="status">{help}</div> : (
            <div className="row">
              <Button variant="primary" size="lg" icon={<Bluetooth />} onClick={() => void connect(false)}>Connect by Bluetooth</Button>
              <button type="button" className="linklike" onClick={() => void connect(true)}>My device is not listed</button>
            </div>
          )}
        </>
      ) : (
        <>
          <div className="row">
            <strong>{link.sensor.name}</strong>
            <Chip tone={link.state === 'live' ? 'ok' : 'warning'}>{link.state === 'live' ? 'connected' : link.state === 'connecting' ? 'connecting…' : 'lost, reconnecting…'}</Chip>
            {reading('battery') !== null && <span className="muted">battery {reading('battery')}%</span>}
          </div>
          <dl className="connect-vitals">
            <div><dt>Heart rate</dt><dd>{num(reading('heart_rate'))}<small>bpm</small></dd></div>
            {latest.spo2 && <div><dt>Oxygen</dt><dd>{num(reading('spo2'))}<small>%</small></dd></div>}
          </dl>
          <p role="status">{status.state === 'waiting' ? `No connection to the control room. ${status.queued} readings are waiting on this page.`
            : status.lastSentAt ? `Sent to the control room ${ago(status.lastSentAt, now)} ago.` : 'Waiting for the first reading.'}</p>
          <p className="muted">{checks.length ? `Checked automatically: ${checks.map(stateLabel).join(', ').toLowerCase()}. For anything else, press SOS.`
            : 'The control room can see these readings, but they are not enough to detect an emergency automatically. If you need help, press SOS.'}</p>
          <p className="field-hint">Keep this page open and on the screen. Phones pause pages in the background.</p>
          <div><Button onClick={disconnect}>Disconnect</Button></div>
        </>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
    </section>
  );
}

/** Keeps the screen on while a sensor is connected; browsers drop the lock whenever the page is hidden. */
function useWakeLock(on: boolean) {
  useEffect(() => {
    if (!on || !('wakeLock' in navigator)) return undefined;
    let lock: WakeLockSentinel | null = null;
    let ended = false;
    const take = async () => {
      if (document.visibilityState !== 'visible') return;
      try {
        const l = await navigator.wakeLock.request('screen');
        if (ended) void l.release(); else lock = l;
      } catch { /* refused, e.g. on low battery */ }
    };
    void take();
    document.addEventListener('visibilitychange', take);
    return () => { ended = true; document.removeEventListener('visibilitychange', take); void lock?.release(); };
  }, [on]);
}

function Location({ uplink }: { uplink: Uplink }) {
  const [on, setOn] = useState(false);
  const [accuracy, setAccuracy] = useState<number | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!on) return undefined;
    let sentAt = 0;
    const id = navigator.geolocation.watchPosition(({ coords }) => {
      setError('');
      setAccuracy(coords.accuracy);
      if (Date.now() - sentAt < LOCATION_EVERY_MS) return;
      sentAt = Date.now();
      uplink.add({ type: 'location', lat: coords.latitude, lng: coords.longitude, accuracy_m: Math.round(coords.accuracy) });
    }, (e) => {
      setError(e.code === e.PERMISSION_DENIED ? 'Location was not allowed. Allow it for this site in the browser settings.' : 'No position yet. It works best outdoors or near a window.');
      if (e.code === e.PERMISSION_DENIED) setOn(false);
    }, { enableHighAccuracy: true, maximumAge: 5000 });
    return () => navigator.geolocation.clearWatch(id);
  }, [on, uplink]);

  return (
    <section className="connect-card" aria-labelledby="loc-title">
      <h2 id="loc-title"><LocateFixed aria-hidden="true" />Your position</h2>
      {on ? <p role="status">{accuracy === null ? 'Finding your position…' : `Sharing your position, accurate to about ${Math.round(accuracy)} m.`}</p>
        : <p>Rescue teams need to know where you are. This uses this phone or computer, not the wearable.</p>}
      <div><Button variant={on ? 'default' : 'primary'} onClick={() => { setAccuracy(null); setOn(!on); }}>{on ? 'Stop sharing position' : 'Share my position'}</Button></div>
      {error && <p className="field-error" role="alert">{error}</p>}
    </section>
  );
}

/** For Fitbits that cannot share heart rate live. The server reads it from the wearer's Google account. */
function Google({ deviceKey, initial }: { deviceKey: string; initial: GoogleHealth }) {
  const [google, setGoogle] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const now = useNow(10_000);

  const attempt = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try { await fn(); } catch (e) { setError(e instanceof ApiError ? e.message : 'Something went wrong. Please try again.'); } finally { setBusy(false); }
  }, []);

  // Back from Google's sign-in page.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (!q.has('state')) return;
    const expected = sessionStorage.getItem(GOOGLE_STATE);
    sessionStorage.removeItem(GOOGLE_STATE);
    window.history.replaceState(null, '', window.location.pathname);
    const code = q.get('code');
    if (!code || !expected || q.get('state') !== expected) { setError('The Google sign-in was not completed.'); return; }
    void attempt(async () => setGoogle((await api.googleFinish(deviceKey, code)).google_health));
  }, [attempt, deviceKey]);

  const start = () => attempt(async () => {
    const { url, state } = await api.googleStart(deviceKey);
    sessionStorage.setItem(GOOGLE_STATE, state);
    window.location.assign(url);
  });
  const unlink = () => attempt(async () => {
    await api.googleUnlink(deviceKey);
    setGoogle({ ...google, linked: false, synced_to: null, error: null });
  });

  return (
    <section className="connect-card" aria-labelledby="google-title">
      <h2 id="google-title">Fitbit without live sharing</h2>
      <p>For a Versa, Sense, Inspire or Charge 5. The control room receives your heart rate each time the Fitbit syncs with your phone, so it is minutes old, not live.</p>
      {google.error && <div className="banner banner--warning" role="alert">{google.error}</div>}
      {google.linked ? (
        <>
          <p role="status">Google Health is connected{google.synced_to ? `. Newest reading ${ago(google.synced_to, now)} ago.` : '. No recent readings yet.'}</p>
          <div><Button busy={busy} onClick={() => void unlink()}>Disconnect Google Health</Button></div>
        </>
      ) : <div><Button busy={busy} onClick={() => void start()}>Sign in with Google</Button></div>}
      {error && <p className="field-error" role="alert">{error}</p>}
    </section>
  );
}

function Guides() {
  return (
    <section aria-labelledby="guides-title">
      <h2 id="guides-title">How to share from your device</h2>
      {DEVICE_GUIDES.map((g) => (
        <details key={g.name} className="connect-guide">
          <summary>{g.name} <Chip tone={g.route === 'live' ? 'ok' : g.route === 'none' ? 'muted' : 'warning'}>{{ live: 'live', app: 'needs an app', delayed: 'delayed', none: 'not supported' }[g.route]}</Chip></summary>
          <p>{g.how}</p>
        </details>
      ))}
    </section>
  );
}
