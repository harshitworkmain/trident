import type { AlertLevel, HealthState, SosRecord, SosSource, SosStatus } from '../api/types';

export type Tone = 'critical' | 'warning' | 'ok' | 'info' | 'accent' | 'muted';

// ─── SOS requests ────────────────────────────────────────────────────────────

export const SOS_FLOW: SosStatus[] = ['pending', 'triaged', 'assigned', 'en_route', 'on_scene', 'resolved'];
export const FINAL: SosStatus[] = ['resolved', 'cancelled'];
export const SOS_LABEL: Record<SosStatus, string> = {
  pending: 'Pending', triaged: 'Triaged', assigned: 'Assigned', en_route: 'En route',
  on_scene: 'On scene', resolved: 'Resolved', cancelled: 'Cancelled',
};
export const SOURCE_LABEL: Record<SosSource, string> = { web: 'Web', sms: 'SMS', wearable: 'Wearable SOS' };

/** Status changes the server accepts (sos.TRANSITIONS), without `assigned`, which needs the assign endpoint. */
const TRANSITIONS: Record<SosStatus, SosStatus[]> = {
  pending: ['triaged', 'cancelled'],
  triaged: ['cancelled'],
  assigned: ['en_route', 'triaged', 'cancelled'],
  en_route: ['on_scene', 'cancelled'],
  on_scene: ['resolved', 'cancelled'],
  resolved: [],
  cancelled: [],
};
export function allowedTransitions(s: SosStatus): SosStatus[] { return TRANSITIONS[s] ?? []; }
export function isOpenSos(s: SosStatus): boolean { return !FINAL.includes(s); }
export function isUnassigned(r: Pick<SosRecord, 'status'>): boolean { return r.status === 'pending' || r.status === 'triaged'; }

export function sosTone(s: SosStatus): Tone {
  switch (s) {
    case 'pending': return 'warning';
    case 'triaged': return 'info';
    case 'resolved': return 'ok';
    case 'cancelled': return 'muted';
    default: return 'accent';
  }
}

export function priorityTone(p: number): Tone {
  return p <= 1 ? 'critical' : p === 2 ? 'warning' : p === 3 ? 'info' : 'muted';
}

/** Minutes after which an unassigned P1/P2 request is highlighted. */
export const WAIT_WARN_MIN = 15;
export function waitingTone(priority: number, waitMin: number | null | undefined): Tone {
  return priority <= 2 && (waitMin ?? 0) >= WAIT_WARN_MIN ? 'warning' : 'muted';
}

// ─── Wearable states ─────────────────────────────────────────────────────────

const STATE_LABEL: Record<string, string> = {
  STABLE: 'Stable', ELEVATED_STRESS: 'Elevated stress', HYPOTHERMIA_RISK: 'Hypothermia risk',
  ASPIRATION_HYPOXIA: 'Aspiration / hypoxia', HEMORRHAGIC_SHOCK: 'Haemorrhagic shock',
  CONCUSSIVE_STASIS: 'Concussive stasis', CRUSH_ENTRAPMENT: 'Crush / entrapment', CARDIAC_ARREST: 'Cardiac arrest',
  LOST_CONTACT: 'Lost contact', SOS_BUTTON: 'SOS button', UNKNOWN: 'Unknown',
  NOT_ASSESSED: 'Not assessed', LIMITED: 'No alarm (limited checks)',
};
export function stateLabel(s: HealthState): string {
  return STATE_LABEL[s] ?? (s.charAt(0) + s.slice(1).toLowerCase()).replace(/_/g, ' ');
}

/** For events that carry a state without its level; matches `alert_level` in fusion.yaml. */
export function alertLevelOf(s: HealthState): AlertLevel {
  if (s === 'STABLE' || s === 'UNKNOWN' || s === 'NOT_ASSESSED' || s === 'LIMITED') return 'none';
  return s === 'ELEVATED_STRESS' ? 'advisory' : 'critical';
}

export function levelTone(l: AlertLevel | null | undefined): Tone {
  return l === 'critical' ? 'critical' : l === 'advisory' ? 'warning' : 'ok';
}

/** Green is kept for a fully assessed, stable wearer. */
export function stateTone(s: HealthState, l: AlertLevel | null | undefined): Tone {
  return s === 'NOT_ASSESSED' ? 'muted' : s === 'LIMITED' ? 'info' : levelTone(l);
}

/** What each state needs from a wearable other than the TRIDENT band before it can be raised. */
export const CHECK_NEEDS: Record<string, string> = {
  CONCUSSIVE_STASIS: 'wrist movement data',
  CARDIAC_ARREST: 'wrist movement, plus beat intervals or reported skin contact',
  ASPIRATION_HYPOXIA: 'live SpO₂',
  CRUSH_ENTRAPMENT: 'wrist movement and beat intervals, after 2 minutes of heart rate',
  HYPOTHERMIA_RISK: 'live skin temperature, plus water contact or a verified heart rate',
  HEMORRHAGIC_SHOCK: 'the TRIDENT band',
  ELEVATED_STRESS: 'the TRIDENT band',
};
