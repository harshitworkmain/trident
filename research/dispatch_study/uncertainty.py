"""Vary all assumed inputs together. Usage: uncertainty.py <part 0-3> <out dir>"""

import sys
from sim import *

part, out = int(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
NR = ['R2', 'R3', 'R4', 'R5', 'R11', 'R13', 'R14']
R = {k: RULES[k] for k in NR}
N, D = 400, 40


def draw(i):
    r = np.random.default_rng(90000 + i)
    u = r.uniform
    f = u(0.2, 0.6)
    a = u(0, 1 - f)
    return dict(
        teams=int(r.integers(12, 19)),
        per_h=u(10, 15),
        crit=u(0.05, 0.25),
        crit_now=u(0.2, 0.8),
        onset_mean=u(30, 120),
        wear=u(0.1, 0.6),
        catch_fall=r.beta(64, 40),
        catch_other=u(0.3, 0.9),
        fa_mult=float(np.exp(u(np.log(0.5), np.log(4)))),
        mix=(f, a, 1 - f - a),
        inj_crit=u(0.3, 0.9),
        inj_other=u(0.05, 0.2),
        setout=u(2, 10),
        scene=u(15, 30),
        handover=u(10, 20),
        shape=u(3, 6.2),
        lag=u(0, 15),
        fall_s=u(60, 180),
        roads=['dry', 'mid', 'severe'][r.integers(3)],
    )


if __name__ == '__main__':
    ids = range(part, N, 4)
    X = []
    P = []
    for i in ids:
        p = BASE | draw(i)
        X.append(many(p, 'travel.npz', D, R, seed0=200000 + 100 * i, procs=1))
        P.append({k: p[k] for k in p})
    np.savez_compressed(
        out / f'unc{part}.npz', x=np.array(X), ids=np.array(list(ids)), p=np.array([json.dumps(q) for q in P])
    )
    print('done', part)
