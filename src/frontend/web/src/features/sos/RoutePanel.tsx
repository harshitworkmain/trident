import { useEffect, useMemo } from 'react';
import { api } from '../../api/client';
import { useLive } from '../../api/live';
import type { RouteLeg, SosDetail, SosRoute } from '../../api/types';
import { ago, num } from '../../lib/format';
import { FINAL } from '../../lib/states';
import { useAsync, type AsyncState } from '../../lib/hooks';
import type { MapMarker, MapTrack } from '../../ui/MapView';
import { Chip, ErrorState, Panel, Skeleton } from '../../ui/primitives';

const RECHECK_MS = 60_000; // times and road conditions drift even when the path stays the same

/** The current road route of a request; reloads when the server announces a new path, and once a minute. */
export function useSosRoute(ref: string, d: SosDetail | undefined): AsyncState<SosRoute | null> {
  const announced = useLive((s) => s.routes[ref]);
  const open = !!d && !FINAL.includes(d.status) && d.latitude != null && d.longitude != null;
  const q = useAsync<SosRoute | null>(() => (open ? api.sosRoute(ref) : Promise.resolve(null)), [ref, open, announced, d?.version]);
  const { reload } = q;
  useEffect(() => {
    if (!open) return undefined;
    const id = window.setInterval(reload, RECHECK_MS);
    return () => window.clearInterval(id);
  }, [open, reload]);
  return q;
}

export function useRouteLayers(r: SosRoute | null | undefined): { tracks: MapTrack[]; markers: MapMarker[] } {
  return useMemo(() => {
    if (!r) return { tracks: [], markers: [] };
    const tracks: MapTrack[] = [{ id: 'exit', points: r.exit.points, tone: 'ok' }];
    if (r.approach) tracks.push({ id: 'approach', points: r.approach.points, tone: 'info', dashed: true });
    const end = r.exit.points[r.exit.points.length - 1];
    return { tracks, markers: end ? [{ id: r.exit.to, kind: 'hospital', lat: end[0], lng: end[1], tone: 'ok', label: r.exit.to }] : [] };
  }, [r]);
}

function Leg({ title, leg, kind }: { title: string; leg: RouteLeg; kind: 'approach' | 'exit' }) {
  return (
    <div className="route-leg">
      <div className="row">
        <span className={`route-key route-key--${kind}`} aria-hidden="true" />
        <strong>{title}</strong>
        <span className="mono">{num(leg.distance_m / 1000, 1)} km · about {num(leg.minutes)} min</span>
      </div>
      {leg.via.length > 0 && <p className="muted">via {leg.via.join(', ')}</p>}
      {leg.flooded_m > 0 && <Chip tone="warning">{num(leg.flooded_m)} m probably flooded, no better way found</Chip>}
      {leg.gap_m > 150 && <p className="muted">Nearest mapped road is {num(leg.gap_m)} m away.</p>}
    </div>
  );
}

export function RoutePanel({ q, now }: { q: AsyncState<SosRoute | null>; now: number }) {
  const r = q.data;
  if (!r && !q.loading && !q.error) return null;
  return (
    <Panel title="Rescue route" actions={r ? <span className="muted mono">{r.weather_live ? 'live weather' : 'no live weather'} · checked {ago(r.checked_at, now)} ago</span> : undefined}>
      {q.error && !r ? <ErrorState error={q.error} onRetry={q.reload} title="No route available" /> : !r ? <Skeleton rows={3} /> : (
        <div className="stack">
          {r.changed_at && <p role="status"><Chip tone="warning">changed {ago(r.changed_at, now)} ago</Chip> New conditions moved this route.</p>}
          {r.approach && <Leg title="Team to caller" leg={r.approach} kind="approach" />}
          <Leg title={`Exit to ${r.exit.to}`} leg={r.exit} kind="exit" />
          {r.alternatives.length > 0 && (
            <p className="muted">Next best: {r.alternatives.map((a) => `${a.to} (${num(a.minutes)} min${a.flooded_m > 0 ? `, ${num(a.flooded_m)} m flooded` : ''})`).join('; ')}</p>
          )}
          {r.reasons.length > 0 && <ul className="evidence">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>}
          <p className="field-hint">Flooding is estimated from terrain, rain, river flow and flood requests, not from observed road closures. Confirm with the team on the ground. {r.attribution}</p>
        </div>
      )}
    </Panel>
  );
}
