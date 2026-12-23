import { useEffect, useMemo, useRef, useState } from 'react';
import { Pause, Play } from 'lucide-react';
import { api } from '../../api/client';
import { FORECAST_VARS, type ReplayEvent, type ReplayFrame, type ReplayRequest, type ReplayWearable, type RouteLeg } from '../../api/types';
import { hhmm, num, titleCase } from '../../lib/format';
import { useAsync } from '../../lib/hooks';
import { priorityTone } from '../../lib/states';
import { MapView, type MapMarker, type MapTrack } from '../../ui/MapView';
import { Button, Chip, Empty, ErrorState, Panel, Priority, Skeleton, Stat, StateChip, StatusChip } from '../../ui/primitives';
import { BandChart } from '../weather/WeatherPage';

const STEP_H = 3; // playback; the slider moves hour by hour
const MIN_FRAME_MS = 1500;
const IST = { timeZone: 'Asia/Kolkata' } as const;
const istDay = (t: string | number) => new Date(t).toLocaleDateString('en-CA', IST);
const istFull = (t: string) => `${new Date(t).toLocaleDateString('en-GB', { ...IST, day: 'numeric', month: 'short', year: 'numeric' })}, ${new Date(t).toLocaleTimeString('en-GB', { ...IST, hour: '2-digit', minute: '2-digit' })}`;

/** Frames already computed, so moving back and forth is instant. */
const cache = new Map<string, Promise<ReplayFrame>>();
function load(id: string, at: string): Promise<ReplayFrame> {
  const key = `${id}|${at}`;
  let p = cache.get(key);
  if (!p) {
    p = api.replayFrame(id, at);
    cache.set(key, p);
    p.catch(() => cache.delete(key));
  }
  return p;
}

function RainStrip({ ev, index }: { ev: ReplayEvent; index: number }) {
  const n = ev.steps.length;
  const max = Math.max(...ev.steps.map((s) => s.rain_mm), 1);
  const wet = ev.steps.map((s, i) => `${i ? 'L' : 'M'}${i + 0.5},${40 - s.wetness * 38}`).join('');
  return (
    <svg viewBox={`0 0 ${n} 40`} preserveAspectRatio="none" role="img" aria-label="Recorded rain per hour, and how wet the ground is, over the whole flood">
      {ev.steps.map((s, i) => s.rain_mm > 0 && <rect key={s.at} x={i} width={0.9} y={40 - (s.rain_mm / max) * 38} height={(s.rain_mm / max) * 38} fill="var(--series-2)" />)}
      <path d={wet} fill="none" stroke="var(--warning)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      <line x1={index + 0.5} x2={index + 0.5} y1={0} y2={40} stroke="var(--accent)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Metres of probably flooded road that the new way avoids, against the dry-day way. */
const avoided = (r: ReplayRequest) => (r.route?.rerouted ? r.route.normal.flooded_m - r.route.exit.flooded_m : -1);

function Leg({ title, leg, kind, flooded }: { title: string; leg: RouteLeg; kind: 'approach' | 'exit' | 'normal'; flooded: string }) {
  return (
    <div className="route-leg">
      <div className="row">
        <span className={`route-key route-key--${kind}`} aria-hidden="true" />
        <strong>{title}</strong>
        <span className="mono">{num(leg.distance_m / 1000, 1)} km{kind !== 'normal' && ` · about ${num(leg.minutes)} min`}</span>
      </div>
      {leg.via.length > 0 && <p className="muted">via {leg.via.join(', ')}</p>}
      {leg.flooded_m > 0 && <Chip tone="warning">{num(leg.flooded_m)} m {flooded}</Chip>}
    </div>
  );
}

function Spark({ data, label, color }: { data: (number | null)[]; label: string; color: string }) {
  const v = data.filter((x): x is number => x != null);
  if (v.length < 10) return null;
  const lo = Math.min(...v);
  const span = Math.max(...v) - lo || 1;
  let pen = 'M';
  const d = data.map((y, i) => {
    if (y == null) { pen = 'M'; return ''; }
    const p = `${pen}${i},${(27 - ((y - lo) / span) * 24).toFixed(1)}`;
    pen = 'L';
    return p;
  }).join('');
  return (
    <div className="spark">
      <span className="muted">{label} <span className="mono">{num(lo)}–{num(lo + (v.length ? Math.max(...v) - lo : 0))}</span></span>
      <svg viewBox={`0 0 ${data.length - 1} 30`} preserveAspectRatio="none" role="img" aria-label={`${label}, last two minutes, ${num(lo)} to ${num(Math.max(...v))}`}>
        <path d={d} fill="none" stroke={color} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
  );
}

const DEVICE: Record<string, string> = { oximeter: 'Finger oximeter', watch: 'Watch', strap: 'Chest strap', band: 'TRIDENT band' };

const RHYTHM = { regular: 'Heart rhythm: regular', irregular: 'Heart rhythm: looks irregular', unclear: 'Heart rhythm: not clear enough to tell' };

function Wearable({ x }: { x: ReplayWearable }) {
  return (
    <li>
      <div className="row"><strong>{x.area}</strong><StateChip state={x.state} level={x.alert_level} /></div>
      <span className="mono">{DEVICE[x.kind] ?? x.kind} · HR {num(x.bpm)} bpm{x.spo2 != null && ` · SpO₂ ${num(x.spo2)}%`}{x.temp_skin_c != null && ` · skin ${num(x.temp_skin_c, 1)} °C`}</span>
      <Spark data={x.series.bpm} label="Heart rate, bpm" color="var(--critical)" />
      <Spark data={x.series.spo2} label="Oxygen, %" color="var(--info)" />
      <Spark data={x.series.acc_max_g} label="Movement, g" color="var(--accent)" />
      {x.notices.map((n) => <span key={n.code}><Chip tone="info">Notice</Chip> {n.text}</span>)}
      {x.rhythm && x.notices.length === 0 && <span className="muted">{RHYTHM[x.rhythm]}</span>}
      {x.evidence.length > 0 && <span className="muted">{x.evidence.join(', ')}</span>}
      <span className="field-hint">Recording: <a href={x.source.url} target="_blank" rel="noreferrer">{x.source.title}</a>, person {x.source.subject}{x.source.note && ` (${x.source.note})`}, {x.source.people}</span>
    </li>
  );
}

function RouteDetail({ r }: { r: ReplayRequest }) {
  if (!r.route) return <Empty title="No road route from here" />;
  const { approach, exit, normal, rerouted } = r.route;
  const saved = avoided(r);
  return (
    <div className="stack">
      <p role="status">
        <Chip tone={rerouted ? 'warning' : 'ok'}>{rerouted ? 'Route changed by the flood' : 'Same way as on a dry day'}</Chip>{' '}
        {rerouted && saved >= 50 && `The new way avoids ${num(saved)} m of probably flooded road.`}
      </p>
      {approach && <Leg title={`${r.team} to caller`} leg={approach} kind="approach" flooded="probably flooded, no better way found" />}
      <Leg title={`Exit to ${exit.to}`} leg={exit} kind="exit" flooded="probably flooded, no better way found" />
      {rerouted && <Leg title={`On a dry day: ${normal.to}`} leg={normal} kind="normal" flooded="of it probably flooded now" />}
      <ul className="evidence">{r.priority_reasons.map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  );
}

function Frame({ f, chosen, onChoose }: { f: ReplayFrame; chosen: string | null; onChoose: (ref: string) => void }) {
  const sel = f.requests.find((r) => r.reference_id === chosen) 
    ?? [...f.requests].sort((a, b) => avoided(b) - avoided(a))[0] as ReplayRequest | undefined;
  const { markers, tracks, fitTo } = useMemo(() => {
    const ms: MapMarker[] = [
      ...f.teams.map((t): MapMarker => ({ id: t.name, kind: 'team', lat: t.lat, lng: t.lng, tone: t.load >= t.capacity ? 'warning' : 'info', label: `${t.name}: ${t.load} of ${t.capacity} busy` })),
      ...f.rivers.filter((r) => r.level > 0).map((r): MapMarker => ({ id: r.name, kind: 'river', lat: r.lat, lng: r.lng, tone: r.level >= 0.5 ? 'critical' : 'warning', label: `${r.name} river: ${num(r.discharge_m3s)} m³/s` })),
      ...f.requests.map((r): MapMarker => ({ id: r.reference_id, kind: 'sos', lat: r.lat, lng: r.lng, tone: priorityTone(r.priority), emphasis: r === sel, label: `${r.area}, P${r.priority} (simulated)` })),
    ];
    const ts: MapTrack[] = [];
    let fit: [number, number][] | undefined;
    if (sel?.route) {
      const { approach, exit, normal, rerouted } = sel.route;
      if (rerouted) ts.push({ id: 'normal', points: normal.points, tone: 'warning', dashed: true });
      if (approach) ts.push({ id: 'approach', points: approach.points, tone: 'info', dashed: true });
      ts.push({ id: 'exit', points: exit.points, tone: 'ok' });
      fit = [...exit.points, ...(rerouted ? normal.points : [])];
      const end = exit.points[exit.points.length - 1];
      if (end) ms.push({ id: 'hospital', kind: 'hospital', lat: end[0], lng: end[1], tone: 'ok', label: exit.to });
    }
    return { markers: ms, tracks: ts, fitTo: fit };
  }, [f, sel]);
  const w = f.current;
  const sum = (q: 'p50' | 'p90') => f.forecast.horizon.slice(0, 24).reduce((a, h) => a + (h.rain_mm?.[q] ?? 0), 0);

  return (
    <>
      <div className="kpi-strip" role="group" aria-label="Conditions at this moment">
        <Stat label="Rain" value={num(w.rain_mm, 1)} unit="mm/h" sub="recorded" />
        <Stat label="Temperature" value={num(w.temp_c, 1)} unit="°C" sub={`humidity ${num(w.rh)}%`} />
        <Stat label="Wind" value={num(w.wind_ms, 1)} unit="m/s" sub={`${num(w.pressure_hpa, 1)} hPa`} />
        <Stat label="Flood conditions" value={num(f.wetness * 100)} unit="%" tone={f.wetness >= 0.8 ? 'critical' : f.wetness >= 0.5 ? 'warning' : undefined} sub="used for the routes" />
        <Stat label="Open requests" value={f.requests.length} sub={`${f.requests.filter((r) => r.status === 'pending').length} waiting · simulated`} />
        <Stat label="People rescued" value={f.rescued} sub="so far · simulated" />
      </div>

      <div className="wx-grid">
        <Panel title="Rescue map" bodyClass="panel-body--flush">
          <div className="replay-map"><MapView markers={markers} tracks={tracks} label="Flood replay map" fitTo={fitTo}
            fitKey={sel ? `${sel.reference_id}|${sel.route?.exit.to}` : f.event} onSelect={(m) => { if (m.kind === 'sos') onChoose(m.id); }} />
            <ul className="map-legend" aria-label="Map legend">
              <li><span className="route-key route-key--exit" />rescue route now</li>
              <li><span className="route-key route-key--normal" />dry-day route</li>
              <li><span className="route-key route-key--approach" />team on its way</li>
            </ul>
          </div>
        </Panel>
        <Panel title="Requests (simulated)" count={f.requests.length} bodyClass="panel-body--flush">
          {f.requests.length === 0 ? <Empty title="No one needs help at this moment">Move to a wetter hour.</Empty> : (
            <ul className="replay-reqs">
              {f.requests.map((r) => (
                <li key={r.reference_id}>
                  <button type="button" aria-pressed={r === sel} onClick={() => onChoose(r.reference_id)}>
                    <Priority p={r.priority} /><strong>{r.area}</strong><StatusChip status={r.status} />
                    {r.route?.rerouted && <Chip tone="warning">rerouted</Chip>}
                    <span className="muted">{r.people_to_rescue} to rescue · {r.team ?? 'waiting for a team'}{r.arrives_at && ` · arrives about ${hhmm(r.arrives_at)}`}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <div className="wx-grid">
        <div className="wx-side">
          <Panel title="Forecast made at this moment, next 48 h" actions={<span className="muted mono">model {f.forecast.model_version}</span>}>
            <p className="chart-legend"><span><span className="lg-line" />median (p50)</span><span><span className="lg-band" />10th–90th percentile</span><span>dashed white: what was then recorded</span></p>
            <p className="muted">Rain over the next 24 h: median {num(sum('p50'))} mm, high case {num(sum('p90'))} mm, recorded afterwards {num(f.outcome.rain_24h_mm)} mm.</p>
            <div className="fcharts">{FORECAST_VARS.map((v) => <BandChart key={v} v={v} fc={f.forecast} actual={f.outcome[v]} />)}</div>
          </Panel>
          <Panel title="Wearables (recorded readings)" count={f.wearables.length}>
            {f.wearables.length === 0 ? <Empty title="No caller with a wearable" /> : (
              <ul className="hazards">{f.wearables.map((x) => <Wearable key={x.reference_id} x={x} />)}</ul>
            )}
          </Panel>
        </div>
        <div className="wx-side">
          <Panel title={sel ? `Rescue route: ${sel.area}` : 'Rescue route'}>
            {sel ? <RouteDetail r={sel} /> : <Empty title="No open request" />}
          </Panel>
          <Panel title="Why roads count as flooded">
            {f.conditions.length ? <ul className="evidence">{f.conditions.map((x) => <li key={x}>{x}</li>)}</ul> : <p className="muted">Dry: no road is avoided.</p>}
          </Panel>
          <Panel title="Hazards forecast" count={f.forecast.hazards.length}>
            {f.forecast.hazards.length === 0 ? <Empty title="No hazards in this horizon" /> : (
              <ul className="hazards">
                {f.forecast.hazards.map((h) => (
                  <li key={`${h.type}${h.from}`}>
                    <div className="row"><Chip tone={h.level === 'warning' ? 'warning' : 'info'}>{h.level}</Chip><strong>{titleCase(h.type)}</strong></div>
                    <span className="mono muted">{istFull(h.from)} → {istFull(h.to)}</span>
                    <p>{h.reason}</p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
      <p className="field-hint">{f.attribution}</p>
    </>
  );
}

function Player({ events }: { events: ReplayEvent[] }) {
  const [ev, setEv] = useState(events[events.length - 1]);
  const at0 = (e: ReplayEvent) => Math.max(0, e.steps.findIndex((s) => s.at === e.peak_at));
  const [index, setIndex] = useState(() => at0(ev));
  const [wanted, setWanted] = useState(index); // follows the slider after a short pause
  const [playing, setPlaying] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  const [frame, setFrame] = useState<ReplayFrame | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);
  const shownAt = useRef(0);
  const last = ev.steps.length - 1;
  const at = ev.steps[wanted].at;

  useEffect(() => {
    const id = window.setTimeout(() => setWanted(index), playing ? 0 : 250);
    return () => window.clearTimeout(id);
  }, [index, playing]);

  useEffect(() => {
    let alive = true;
    setError(null);
    load(ev.id, at).then((f) => { if (alive) { setFrame(f); shownAt.current = Date.now(); } })
      .catch((e: Error) => { if (alive) { setError(e); setPlaying(false); } });
    return () => { alive = false; };
  }, [ev, at, retry]);

  const ready = frame?.event === ev.id && frame.at === ev.steps[index].at;
  // Playback: the next moment is computed while this one is on screen.
  useEffect(() => {
    if (!playing || !ready) return undefined;
    if (index >= last) { setPlaying(false); return undefined; }
    const next = Math.min(last, index + STEP_H);
    let alive = true;
    let id = 0;
    load(ev.id, ev.steps[next].at).catch(() => undefined).then(() => {
      if (alive) id = window.setTimeout(() => setIndex(next), Math.max(0, MIN_FRAME_MS - (Date.now() - shownAt.current)));
    });
    return () => { alive = false; window.clearTimeout(id); };
  }, [playing, ready, index, last, ev]);

  const choose = (e: ReplayEvent) => { const i = at0(e); setPlaying(false); setChosen(null); setEv(e); setIndex(i); setWanted(i); };
  const go = (i: number) => { setPlaying(false); setIndex(Math.max(0, Math.min(last, i))); };
  const pickDay = (day: string) => {
    if (!day) return;
    const same = ev.steps[index].at.slice(11);
    const days = ev.steps.flatMap((s, i) => (istDay(s.at) === day ? [i] : []));
    if (days.length) go(days.find((i) => ev.steps[i].at.slice(11) === same) ?? days[0]);
  };

  return (
    <>
      <Panel>
        <div className="replay-bar">
          <div className="replay-pick">
            <div className="field"><span className="field-label">Flood year</span>
              <div className="segmented" role="group" aria-label="Flood year">
                {events.map((e) => <button key={e.id} type="button" aria-pressed={e.id === ev.id} onClick={() => choose(e)}>{e.id}</button>)}
              </div>
            </div>
            <label className="field"><span className="field-label">Date</span>
              <input className="input" type="date" min={ev.start} max={ev.end} value={istDay(ev.steps[index].at)} onChange={(e) => pickDay(e.target.value)} />
            </label>
            <Button variant="primary" icon={playing ? <Pause /> : <Play />} onClick={() => (playing ? setPlaying(false) : index >= last ? (setIndex(0), setPlaying(true)) : setPlaying(true))}>{playing ? 'Pause' : 'Play'}</Button>
            <Button onClick={() => go(at0(ev))}>Go to the peak</Button>
            <time className="replay-time" dateTime={ev.steps[index].at}>{istFull(ev.steps[index].at)}</time>
          </div>
          <div className="replay-track">
            <RainStrip ev={ev} index={index} />
            <input type="range" min={0} max={last} value={index} aria-label="Hour of the flood" aria-valuetext={istFull(ev.steps[index].at)} onChange={(e) => go(Number(e.target.value))} />
          </div>
          <p className="chart-legend"><span><span className="lg-swatch" style={{ background: 'var(--series-2)' }} />recorded rain</span><span><span className="lg-swatch" style={{ background: 'var(--warning)' }} />how wet the ground was</span><span>{ev.title} · times are Indian time</span></p>
        </div>
      </Panel>

      <div className="banner banner--info">
        <div>
          <strong>Past flood, simulated callers.</strong> Weather and river values are historical records and model reconstructions. The forecast, flood warnings and routes are computed now by Trident from what was known at the chosen hour. The callers and the rescue teams' actions are invented, in areas named by{' '}
          {ev.sources.map((s, i) => <span key={s.url}>{i > 0 && ' and '}<a href={s.url} target="_blank" rel="noreferrer">{s.title}</a></span>)}. Their wearable readings are real recordings of other people, hospital patients and study volunteers, that the health models never trained on. The forecast model was trained on years that include this flood, so this is a demonstration and not an accuracy test.
          {ev.note && <> {ev.note}</>}
        </div>
      </div>

      {error ? <ErrorState error={error} onRetry={() => setRetry((n) => n + 1)} title="This moment could not be computed" /> : frame?.event !== ev.id ? (
        <><p role="status" className="muted">Running the forecast and route models for this moment…</p><Skeleton rows={10} /></>
      ) : (
        <div className={`stack ${ready ? '' : 'replay-busy'}`} aria-busy={!ready}><Frame f={frame} chosen={chosen} onChoose={setChosen} /></div>
      )}
    </>
  );
}

export default function ReplayPage() {
  const q = useAsync(() => api.replayEvents(), []);
  return (
    <div className="page">
      <div className="page-head"><h1>Flood replay</h1><span className="muted">See how Trident responds to a real past flood</span></div>
      {q.error && !q.data ? <ErrorState error={q.error} onRetry={q.reload} /> : !q.data ? <><p role="status" className="muted">Preparing the floods and the wearable recordings. The first time can take half a minute…</p><Skeleton rows={8} /></> : <Player events={q.data} />}
    </div>
  );
}
