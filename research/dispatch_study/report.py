"""Every simulation number used in the paper. Usage: report.py <results dir>"""

import sys
from summary import *

R = load(sys.argv[1])
N = list(RULES)[: R['oat|main'].shape[1]]  # results_v2 has the first 15 rules
J = COLS.index


def d(k, a, b, c, n=N):
    r = R[k]
    m, h = ci(r[:, n.index(a), J(c)] - r[:, n.index(b), J(c)])
    return f'{m:.3f} ({m-h:.3f} to {m+h:.3f})'


M = R['oat|main']
print('TABLE 6')
for i, n in enumerate(N):
    print(
        n,
        ' | '.join(
            f'{ci(M[:, i, J(c)])[0]:.2f}'
            for c in (
                'crit_wait',
                'crit_wearer_wait',
                'crit_nonwearer_wait',
                'crit_within60',
                'all_wait',
                'max_wait',
                'busy',
                'busy_day',
                'pct_crit_at_arrival',
            )
        ),
        '| moves/1000 %.2f wrong %.2f | runs with move %d'
        % (
            10 * M[:, i, J('moves_per100')].mean(),
            10 * M[:, i, J('wrong_per100')].mean(),
            (M[:, i, J('moves_per100')] > 0).sum(),
        ),
    )
P = [
    ('R4', 'R3'),
    ('R5', 'R3'),
    ('R5', 'R4'),
    ('R2', 'R3'),
    ('R13', 'R3'),
    ('R13', 'R2'),
    ('R14', 'R13'),
    ('R15', 'R13'),
    ('R14', 'R2'),
    ('R11', 'R2'),
    ('R10', 'R3'),
    ('R6', 'R5'),
    ('R8', 'R6'),
    ('R9', 'R6'),
]
for k in (
    'oat|main',
    'oat|falls only',
    'oat|others only',
    'oat|fall setting 0.6 (tuned)',
    'oat|step 3 s',
    'oat|lag=5.0',
    'oat|lag=15.0',
):
    print('\n##', k)
    for a, b in P:
        print(
            f'{a}-{b}',
            ' || '.join(
                f'{c} {d(k, a, b, c)}'
                for c in ('crit_wait', 'crit_wearer_wait', 'crit_nonwearer_wait', 'crit_at_arrival_wait')
            ),
            '||',
            d(k, a, b, 'wrong_per100') if b == 'R6' else '',
        )
print('\nSCENARIOS (all critical; wearers)')
for k in R:
    if k.startswith('oat|'):
        print(
            f'{k[4:]:26s} busy R3 {100 * R[k][:, 2, J("busy")].mean():4.0f}',
            '| R4-R3',
            d(k, 'R4', 'R3', 'crit_wait'),
            '| R5-R3',
            d(k, 'R5', 'R3', 'crit_wait'),
            ';',
            d(k, 'R5', 'R3', 'crit_wearer_wait'),
            '| R14-R13',
            d(k, 'R14', 'R13', 'crit_wait'),
            ';',
            d(k, 'R14', 'R13', 'crit_wearer_wait'),
            '| R2-R3',
            d(k, 'R2', 'R3', 'crit_wait'),
            '| R13-R2',
            d(k, 'R13', 'R2', 'crit_wait'),
            '| R11-R2 w',
            d(k, 'R11', 'R2', 'crit_wearer_wait'),
            '| R7 moves %.3f' % (10 * R[k][:, 6, J('moves_per100')].mean()),
        )
