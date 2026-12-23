import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, CircleSlash, FlaskConical, Loader2, Play, Plus, Siren, Square, Trash2, Unplug, Wifi, XCircle } from 'lucide-react';
import { api, ApiError } from '../../api/client';
import { reloadSnapshot } from '../../api/live';
import { EMERGENCY_TYPES, type DemoOptions, type DemoRun, type DemoScenario, type DemoStatus, type DemoWearer, type EmergencyType } from '../../api/types';
import { useAsync } from '../../lib/hooks';
import { Button, Chip, Empty, ErrorState, Panel, Skeleton, StateChip } from '../../ui/primitives';
import { ConfirmDialog } from '../../ui/Dialog';
import { useErrorToast, useToast } from '../../ui/Toast';

type Act = (fn: () => Promise<unknown>) => Promise<boolean>;
const SOURCE: Record<DemoScenario['source'], string> = { recorded: 'real recording', injected: 'injected signal', none: '' };
const SMS = 'SOS 13.0450,80.2100 P3 I1 Tflood elderly, first floor';
const val = (v: number | null | undefined, unit: string, digits = 0) => (v == null ? '—' : `${v.toFixed(digits)} ${unit}`);

// ─── Wearers ─────────────────────────────────────────────────────────────────

function Wearer({ w, o, act }: { w: DemoWearer; o: DemoOptions; act: Act }) {
  const [open, setOpen] = useState(false);
  const [ramp, setRamp] = useState(30);
  const [draft, setDraft] = useState<Record<string, number | true>>({});
  const on = Object.keys(w.signals).length > 0;
  const send = (signals: Record<string, number | true>, ramp_s: number) => act(() => api.demoChange(w.device_id, { signals, ramp_s }));
  const preset = o.presets.find((p) => JSON.stringify(p.signals) === JSON.stringify(w.signals));
  const toggle = (id: string, v: number | true) => setDraft((d) => {
    const { [id]: had, ...rest } = d;
    return had === undefined ? { ...d, [id]: v } : rest;
  });
  return (
    <li className="demo-wearer">
      <div className="row">
        <Link to={`/wearables/${encodeURIComponent(w.device_id)}`} className="mono">{w.device_id}</Link>
        {w.state.ml_health_state ? <StateChip state={w.state.ml_health_state} level={w.state.alert_level} /> : <Chip>Starting</Chip>}
        {!w.link && <Chip tone="warning">Connection cut, {w.buffered} readings kept</Chip>}
        {w.sos_ref && <Link to={`/sos/${encodeURIComponent(w.sos_ref)}`} className="mono">{w.sos_ref}</Link>}
        {w.sos_waiting && <Chip tone="info">SOS waiting for confirmation</Chip>}
      </div>
      <p className="muted demo-small">{w.label}{w.speed > 1 ? ` · clock at ${w.speed}×` : ''} · {w.sent} readings accepted{w.duplicates ? `, ${w.duplicates} sent twice` : ''}</p>
      <p className="mono demo-small">
        {val(w.values.bpm, 'bpm')} · SpO₂ {val(w.values.spo2, '%')}
        {w.device === 'band' && <> · skin {val(w.values.skin_c, '°C', 1)} · movement {val(w.values.acc_std_g, 'g', 2)}</>}
      </p>
      {w.error && <p className="field-error" role="alert">{w.error}</p>}
      <div className="row">
        {w.device === 'band' && (
          <select className="select demo-inject" aria-label={`Inject into ${w.device_id}`} value={preset?.id ?? (on ? 'custom' : '')}
            onChange={(e) => {
              const p = o.presets.find((x) => x.id === e.target.value);
              void send(p?.signals ?? {}, p?.ramp_s ?? 10);
            }}>
            <option value="">Recording as it is</option>
            {o.presets.map((p) => <option key={p.id} value={p.id}>Inject: {p.label}</option>)}
            {on && !preset && <option value="custom" disabled>Own mix of signals</option>}
          </select>
        )}
        {w.device === 'band' && <Button size="sm" aria-expanded={open} onClick={() => { setDraft(w.signals); setOpen(!open); }}>Fine control</Button>}
        <Button size="sm" icon={w.link ? <Unplug /> : <Wifi />} onClick={() => void act(() => api.demoChange(w.device_id, { link: !w.link }))}>{w.link ? 'Cut connection' : 'Reconnect'}</Button>
        <Button size="sm" icon={<Siren />} onClick={() => void act(() => api.demoChange(w.device_id, { sos: true }))}>Press SOS</Button>
        <Button size="sm" variant="ghost" icon={<Trash2 />} onClick={() => void act(() => api.demoRemove(w.device_id))}>Stop</Button>
      </div>
      {open && (
        <div className="demo-fine">
          {o.numbers.map((n) => {
            const v = draft[n.id];
            return (
              <label key={n.id} className="demo-slider">
                <span className="check-inline"><input type="checkbox" checked={v !== undefined} onChange={() => toggle(n.id, n.start)} /> {n.label}</span>
                <input type="range" min={n.min} max={n.max} step={n.max - n.min > 20 ? 1 : 0.1} value={typeof v === 'number' ? v : n.start} disabled={v === undefined}
                  aria-label={n.label} onChange={(e) => setDraft({ ...draft, [n.id]: Number(e.target.value) })} />
                <span className="mono">{typeof v === 'number' ? `${v} ${n.unit}` : 'as recorded'}</span>
              </label>
            );
          })}
          <div className="row">
            {o.switches.map((s) => (
              <label key={s.id} className="check-inline"><input type="checkbox" checked={draft[s.id] !== undefined} onChange={() => toggle(s.id, true)} /> {s.label}</label>
            ))}
          </div>
          <div className="row">
            <label className="check-inline">Reach these values over
              <select className="select" value={ramp} onChange={(e) => setRamp(Number(e.target.value))}>
                {[0, 30, 60, 300].map((s) => <option key={s} value={s}>{s === 0 ? 'no time' : s < 120 ? `${s} s` : `${s / 60} min`}</option>)}
              </select>
              of the wearer's time
            </label>
            <Button size="sm" variant="primary" onClick={() => void send(draft, ramp)}>Apply</Button>
          </div>
        </div>
      )}
    </li>
  );
}

function Wearers({ st, o, act }: { st: DemoStatus; o: DemoOptions; act: Act }) {
  const [rec, setRec] = useState(o.recordings[0]?.id ?? '');
  const [speed, setSpeed] = useState(1);
  const [req, setReq] = useState(false);
  const [busy, setBusy] = useState(false);
  const cur = o.recordings.find((r) => r.id === rec);
  const add = async () => { setBusy(true); await act(() => api.demoAdd({ recording: rec, speed: cur?.device === 'band' ? speed : 1, with_request: req })); setBusy(false); };
  return (
    <Panel title="Wearers" count={st.wearers.length} bodyClass="stack"
      footer="Readings come from real recordings. An injected signal replaces part of one: it shows that the logic reacts, not how accurate it is on patients.">
      <div className="demo-add">
        <label className="field"><span className="field-label">Recording</span>
          <select className="select" value={rec} onChange={(e) => setRec(e.target.value)}>
            {o.recordings.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select>
        </label>
        <label className="field"><span className="field-label">Speed</span>
          <select className="select" value={cur?.device === 'band' ? speed : 1} disabled={cur?.device !== 'band'} onChange={(e) => setSpeed(Number(e.target.value))}>
            {o.speeds.map((s) => <option key={s} value={s}>{s === 1 ? 'Real time' : `${s}×`}</option>)}
          </select>
        </label>
        <Button variant="primary" icon={<Plus />} busy={busy} disabled={st.wearers.length >= o.max_wearers} onClick={() => void add()}>Add wearer</Button>
      </div>
      <label className="check-inline"><input type="checkbox" checked={req} onChange={(e) => setReq(e.target.checked)} /> This person has also asked for help (request linked to the wearable)</label>
      {cur && <p className="muted demo-small">Source: <a href={cur.url} target="_blank" rel="noreferrer">{cur.dataset}</a></p>}
      {st.wearers.length === 0 ? <Empty title="No demo wearers yet" /> : <ul className="demo-list">{st.wearers.map((w) => <Wearer key={w.device_id} w={w} o={o} act={act} />)}</ul>}
    </Panel>
  );
}

// ─── Callers and teams ───────────────────────────────────────────────────────

function Callers({ st, act }: { st: DemoStatus; act: Act }) {
  const [f, setF] = useState({ emergency_type: 'flood' as EmergencyType, people_to_rescue: 5, people_injured: 3, supplies: 'none' as 'adequate' | 'limited' | 'critical' | 'none', elderly: false, children: false });
  const [sms, setSms] = useState(SMS);
  const [sent, setSent] = useState(false);
  const post = async (repeat: boolean) => { if (await act(() => api.demoRequest({ ...f, repeat }))) setSent(true); };
  const n = (v: string, lo: number) => Math.min(500, Math.max(lo, Number(v) || lo));
  return (
    <Panel title="Callers and teams" bodyClass="stack">
      <div className="demo-form">
        <label className="field"><span className="field-label">Emergency</span>
          <select className="select" value={f.emergency_type} onChange={(e) => setF({ ...f, emergency_type: e.target.value as EmergencyType })}>
            {EMERGENCY_TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>)}
          </select>
        </label>
        <label className="field"><span className="field-label">People</span><input className="input" type="number" min={1} max={500} value={f.people_to_rescue} onChange={(e) => setF({ ...f, people_to_rescue: n(e.target.value, 1) })} /></label>
        <label className="field"><span className="field-label">Injured</span><input className="input" type="number" min={0} max={500} value={f.people_injured} onChange={(e) => setF({ ...f, people_injured: n(e.target.value, 0) })} /></label>
        <label className="field"><span className="field-label">Food and water</span>
          <select className="select" value={f.supplies} onChange={(e) => setF({ ...f, supplies: e.target.value as typeof f.supplies })}>
            {['adequate', 'limited', 'critical', 'none'].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <div className="row">
        <label className="check-inline"><input type="checkbox" checked={f.elderly} onChange={(e) => setF({ ...f, elderly: e.target.checked })} /> Elderly</label>
        <label className="check-inline"><input type="checkbox" checked={f.children} onChange={(e) => setF({ ...f, children: e.target.checked })} /> Children</label>
        <Button variant="primary" onClick={() => void post(false)}>Send web request</Button>
        <Button disabled={!sent} title="Same phone and place as the last one" onClick={() => void post(true)}>Same person asks again</Button>
      </div>
      <form className="demo-sms" onSubmit={(e) => { e.preventDefault(); void act(() => api.demoRequest({ sms })); }}>
        <label className="field"><span className="field-label">SMS text</span><input className="input mono" maxLength={160} value={sms} onChange={(e) => setSms(e.target.value)} /></label>
        <Button type="submit" disabled={!sms.trim()}>Send SMS</Button>
      </form>
      <div className="row">
        <span>Teams on duty: <span className="mono">{st.teams.on_duty} of {st.teams.total}</span></span>
        <Button size="sm" disabled={st.teams.on_duty === 0} onClick={() => void act(() => api.demoTeams(false))}>Take all teams off duty</Button>
        <Button size="sm" disabled={st.teams.taken_off === 0} onClick={() => void act(() => api.demoTeams(true))}>Bring them back</Button>
      </div>
    </Panel>
  );
}

// ─── Scenarios ───────────────────────────────────────────────────────────────

const busyRun = (r?: DemoRun) => r?.status === 'running' || r?.status === 'waiting';

function RunMark({ r }: { r?: DemoRun }) {
  if (!r) return null;
  if (r.status === 'passed') return <Chip tone="ok"><CheckCircle2 size={13} aria-hidden="true" /> Passed, {r.seconds.toFixed(0)} s</Chip>;
  if (r.status === 'failed') return <Chip tone="critical"><XCircle size={13} aria-hidden="true" /> Failed</Chip>;
  if (r.status === 'skipped') return <Chip><CircleSlash size={13} aria-hidden="true" /> Skipped</Chip>;
  return <Chip tone="info">{r.status === 'running' ? <><Loader2 size={13} className="spin" aria-hidden="true" /> {r.seconds.toFixed(0)} s</> : 'Waiting'}</Chip>;
}

function Scenarios({ st, o, act }: { st: DemoStatus; o: DemoOptions; act: Act }) {
  const [speed, setSpeed] = useState(10);
  const run = (ids: string[]) => void act(() => api.demoRun(ids, speed));
  const can = (list: DemoScenario[]) => list.filter((s) => !s.script_only && !busyRun(st.runs[s.id])).map((s) => s.id);
  const runs = Object.values(st.runs);
  const passed = runs.filter((r) => r.status === 'passed').length;
  const failed = runs.filter((r) => r.status === 'failed').length;
  return (
    <Panel title="Scenarios" count={o.scenarios.length}
      actions={(
        <>
          {runs.length > 0 && <span className="muted" role="status">{passed} passed, {failed} failed</span>}
          <label className="check-inline">Band clock
            <select className="select" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{o.speeds.map((s) => <option key={s} value={s}>{s === 1 ? 'real time' : `${s}×`}</option>)}</select>
          </label>
          {runs.some(busyRun) && <Button size="sm" icon={<Square />} onClick={() => void act(() => api.demoStopRuns())}>Stop</Button>}
          <Button size="sm" variant="primary" icon={<Play />} disabled={!can(o.scenarios).length} onClick={() => run(can(o.scenarios))}>Run all</Button>
        </>
      )}>
      {o.groups.map((g) => {
        const list = o.scenarios.filter((s) => s.group === g.id);
        return (
          <section key={g.id} className="demo-group" aria-label={g.title}>
            <div className="row"><h3>{g.title}</h3>{can(list).length > 0 && <Button size="sm" variant="ghost" onClick={() => run(can(list))}>Run group</Button>}</div>
            <ul className="demo-list">
              {list.map((s) => {
                const r = st.runs[s.id];
                return (
                  <li key={s.id}>
                    <details open={r?.status === 'failed' || undefined}>
                      <summary>
                        <span className="demo-title">{s.title} {s.source !== 'none' && <Chip tone={s.source === 'injected' ? 'warning' : 'muted'}>{SOURCE[s.source]}</Chip>}
                          <span className="muted demo-small">Must happen: {s.expected}</span></span>
                        <RunMark r={r} />
                        {s.script_only
                          ? <Chip title="Stops or breaks a server, so it only runs from the script, on a throwaway copy">Script only</Chip>
                          : <Button size="sm" icon={<Play />} aria-label={`Run: ${s.title}`} disabled={busyRun(r)} onClick={(e) => { e.preventDefault(); run([s.id]); }}>Run</Button>}
                      </summary>
                      {r?.lines.length ? (
                        <ol className="demo-steps">
                          {r.lines.map((l, i) => (
                            <li key={i} data-ok={l.ok ?? ''}><span className="mono">{l.t.toFixed(1)} s</span><span>{l.ok === true ? '✓ ' : l.ok === false ? '✗ ' : ''}{l.text}</span></li>
                          ))}
                        </ol>
                      ) : <p className="muted demo-small">{s.script_only ? <>Run it with <code className="mono">python -m src.backend.app.tools.demo {s.id}</code></> : `Not run yet. Takes about ${s.seconds} s.`}</p>}
                    </details>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </Panel>
  );
}

function Log({ st }: { st: DemoStatus }) {
  const rows = useMemo(() => [...st.log].reverse(), [st.log]);
  return (
    <Panel title="What happened" footer="Blue: what the demo did. Plain: what the platform decided.">
      {rows.length === 0 ? <Empty title="Nothing yet" /> : (
        <ol className="demo-log">
          {rows.map((e) => (
            <li key={`${e.at}-${e.n}`} data-side={e.side} data-level={e.level}>
              <time className="mono">{new Date(e.at * 1000).toLocaleTimeString('en-GB')}</time>
              <span className="mono">{e.who}</span><span>{e.text}</span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

export default function DemoPage() {
  const o = useAsync(() => api.demoOptions(), []);
  const [st, setSt] = useState<DemoStatus | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [ending, setEnding] = useState(false);
  const [ask, setAsk] = useState(false);
  const toast = useToast();
  const failed = useErrorToast();

  const poll = useCallback(async () => {
    try { setSt(await api.demo()); setErr(null); } catch (e) { if (e instanceof ApiError) setErr(e); }
  }, []);
  useEffect(() => {
    let live = true;
    let timer: number;
    const loop = async () => { if (!document.hidden) await poll(); if (live) timer = window.setTimeout(loop, 1500); };
    void loop();
    return () => { live = false; window.clearTimeout(timer); };
  }, [poll]);

  const act: Act = async (fn) => {
    try { await fn(); return true; } catch (e) { failed(e, 'The demo step did not work'); return false; } finally { void poll(); }
  };
  const end = async () => {
    setEnding(true);
    try {
      const r = await api.demoEnd();
      toast({ tone: 'ok', title: 'Demo ended', message: `Removed ${r.requests} requests and ${r.devices} wearables` });
      (['sos', 'alerts', 'devices', 'teams', 'rov', 'capacity'] as const).forEach((k) => void reloadSnapshot(k));
      setAsk(false);
    } catch (e) { failed(e, 'Could not end the demo'); } finally { setEnding(false); void poll(); }
  };

  const e = o.error ?? (st ? null : err);
  return (
    <div className="page">
      <div className="page-head">
        <h1>Demo control</h1>
        <span className="muted">Play wearers, callers and faults, and watch the platform react on the other pages</span>
        <Button className="page-head-right" variant="danger" icon={<Trash2 />} disabled={!st || (!st.has_data && !st.log.length)} onClick={() => setAsk(true)}>End demo</Button>
      </div>
      {e && !(o.data && st) ? <ErrorState error={e} onRetry={() => { o.reload(); void poll(); }} /> : !o.data || !st ? <Skeleton rows={8} /> : (
        <>
          <p className="demo-note"><FlaskConical size={16} aria-hidden="true" /> Demo entries go through the real platform and its database, next to real ones. Their devices are named <span className="mono">DEMO-</span>, and End demo deletes them all.</p>
          <div className="demo-grid">
            <div className="stack-lg"><Wearers st={st} o={o.data} act={act} /><Callers st={st} act={act} /><Log st={st} /></div>
            <Scenarios st={st} o={o.data} act={act} />
          </div>
        </>
      )}
      <ConfirmDialog open={ask} title="End the demo?" danger busy={ending} confirmLabel="End and delete"
        body="This stops all demo wearers and scenarios, puts the teams back on duty and deletes the demo's requests, alerts and wearables. Real entries are not touched."
        onConfirm={() => void end()} onClose={() => setAsk(false)} />
    </div>
  );
}
