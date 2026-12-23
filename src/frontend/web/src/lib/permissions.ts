import type { Role, SosRecord, User } from '../api/types';

// Mirrors the role checks in src/backend/app/api/routes.py (docs/USER_GUIDE.md §1). It only decides
// what the console offers; the server makes the final decision.
const ROLES = {
  'sos.status': ['admin', 'dispatcher', 'responder'],
  'sos.assign': ['admin', 'dispatcher'],
  'sos.reallocate': ['admin', 'dispatcher'],
  'sos.link_device': ['admin', 'dispatcher'],
  'sos.note': ['admin', 'dispatcher', 'responder'],
  'alert.ack': ['admin', 'dispatcher', 'responder'],
  'alert.resolve': ['admin', 'dispatcher', 'responder'],
  'device.command': ['admin', 'dispatcher'],
  'team.edit': ['admin', 'dispatcher'],
  'rov.control': ['admin', 'dispatcher'],
  'rov.stop': ['admin', 'dispatcher', 'responder'],
  'users.admin': ['admin'],
} satisfies Record<string, Role[]>;

export type Action = keyof typeof ROLES;

export function can(user: User | null, action: Action, sos?: Pick<SosRecord, 'assigned_team'>): boolean {
  if (!user || !(ROLES[action] as Role[]).includes(user.role)) return false;
  // Responders may only move requests assigned to their own team.
  if (action === 'sos.status' && user.role === 'responder') {
    return !!sos?.assigned_team && user.team_id != null && String(sos.assigned_team.id) === String(user.team_id);
  }
  return true;
}
