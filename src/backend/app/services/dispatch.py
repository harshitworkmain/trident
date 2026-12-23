"""Which team should go: the one that can be there first on today's roads.

Shared by the live auto-dispatch (sos.py) and the flood replay, so the replay shows the real rule.
Expected arrival = driving time on the flood-aware roads + BUSY_MIN x how full the team already is. For a P1 request a
team that leaves without waiting for a confirmation (AUTO_DEPLOY) gets a head start of AUTO_START_MIN. Both constants
are judgement, not measured. Without a road map the old order applies: load, then straight-line distance.
"""

from __future__ import annotations

from typing import List, NamedTuple, Optional

BUSY_MIN = 60.0             # a completely full team would be an hour behind an idle one
AUTO_START_MIN = 15.0


class Candidate(NamedTuple):
    id: object
    load: int
    capacity: int
    auto: bool                     # deployment_mode == AUTO_DEPLOY
    minutes: Optional[float]       # driving time to the caller; None = no road route known
    distance: float                # straight line, any unit: only compared with each other


def best(teams: List[Candidate], priority: int) -> Optional[Candidate]:
    """The team to send among those with free capacity, or None."""
    free = [t for t in teams if t.load < t.capacity]
    if not free:
        return None

    def share(t: Candidate) -> float:
        return round(t.load / max(t.capacity, 1), 2)

    if all(t.minutes is None for t in free):
        return min(free, key=lambda t: (not (priority == 1 and t.auto), share(t), t.distance))
    return min(free, key=lambda t: (t.minutes is None, (t.minutes or 0.0) + BUSY_MIN * share(t)
                                    - (AUTO_START_MIN if priority == 1 and t.auto else 0.0), t.distance))
