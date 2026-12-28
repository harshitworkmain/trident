"""Tables from the full runs. Usage: summary.py <results dir> <group> [scenario]"""

import sys
import numpy as np
from sim import COLS, RULES


def load(d):
    z = [np.load(f'{d}/part{i}.npz') for i in range(4)]
    return {k: np.concatenate([x[k] for x in z]) for k in z[0].files if all(k in x.files for x in z)}


def ci(x):
    x = x[np.isfinite(x)]
    return x.mean(), 1.96 * x.std(ddof=1) / len(x) ** 0.5


if __name__ == '__main__':
    R = load(sys.argv[1])
    r = R[sys.argv[2]]
    names = sys.argv[3].split(',') if len(sys.argv) > 3 else list(RULES)
    for i, n in enumerate(names):
        print(n, '  '.join(f'{c}={ci(r[:, i, j])[0]:.2f}±{ci(r[:, i, j])[1]:.2f}' for j, c in enumerate(COLS)))
