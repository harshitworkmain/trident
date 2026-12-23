"""Draw the TRIDENT wearable result figures and tables from results saved during training.

No model is run and nothing is simulated. Sources:
  data/Parquet/<head>_oof.parquet               true label and every model's score for each window (not in git)
  data/JSON/<head>.json                         tournament results with fold scores (not in git)
  docs/reports/MODEL_TOURNAMENT_RESULTS.md      cross-checked against the JSON files
  models/wearable/<head>/2.0.0/                 final model metrics and calibration
The script stops if the recomputed scores disagree with the saved ones.
Run from anywhere:  python docs/reports/result_figures/make_figures.py
Needs matplotlib, python-docx, pandas, pyarrow and scikit-learn.
"""
import csv
import json
import re
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score, precision_recall_curve,
                             roc_auc_score, roc_curve)
from sklearn.model_selection import GroupKFold

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
MD = (ROOT / 'docs/reports/MODEL_TOURNAMENT_RESULTS.md').read_text(encoding='utf-8')

BLUE, ORANGE, AQUA = '#257de0', '#f47230', '#00b894'
INK, INK2, GRID, GREY = '#191919', '#666666', '#e4e4e4', '#b4b4b4'
SEQ = LinearSegmentedColormap.from_list('seq', ['#eef5fe', '#cce3fd', '#84b9f3', '#338ced', '#1757ac', '#0e3d7e'])
plt.rcParams.update({'font.family': 'sans-serif', 'font.sans-serif': ['Arial', 'DejaVu Sans'], 'font.size': 9,
                     'text.color': INK, 'axes.labelcolor': INK2, 'xtick.color': INK2, 'ytick.color': INK,
                     'axes.edgecolor': GRID, 'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': .7, 'axes.axisbelow': True,
                     'axes.titlesize': 10, 'axes.titleweight': 'bold', 'axes.titlelocation': 'left',
                     'xtick.major.size': 0, 'ytick.major.size': 0, 'legend.frameon': False,
                     'pdf.fonttype': 42, 'svg.fonttype': 'none'})

HEADS = ['stress', 'fall', 'activity', 'hr_trust', 'rhythm']
NAME = dict(stress='Stress', fall='Fall', activity='Activity', hr_trust='HR-trust', rhythm='Rhythm')
SECTION = dict(stress='## Stress (', fall='## Fall / impact', activity='## Activity intensity',
               hr_trust='## Heart-rate trust', rhythm='## Heart rhythm')
MODELS = ['minirocket', 'cnn1d', 'extratrees', 'xgboost', 'lightgbm', 'mlp', 'logreg']
MNAME = dict(minirocket='MiniRocket', cnn1d='1D-CNN', extratrees='Extra-Trees', xgboost='XGBoost',
             lightgbm='LightGBM', mlp='MLP', logreg='Logistic reg.')
DNAME = dict(wesad='WESAD', sisfall='SisFall', upfall='UP-Fall', capture24='Capture-24', ppg_dalia='PPG-DaLiA',
             afdb='AFDB', ltafdb='LTAFDB', mitbih='MIT-BIH', stress_predict='Stress-Predict', hifd='HIFD', pamap2='PAMAP2')
SERVED = dict(stress=['minirocket'], fall=['extratrees', 'cnn1d'], activity=['extratrees'],
              hr_trust=['cnn1d', 'extratrees'], rhythm=['cnn1d'])


# ── read the saved numbers ───────────────────────────────────────────────────
def section(head):
    s = MD.index(SECTION[head])
    e = MD.find('\n## ', s + 5)
    return MD[s:e if e > 0 else None]


def stage(head, n):
    sec = section(head)
    lines = sec[sec.index(f'### Stage {n} '):].splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith('| Model'))
    cols = [c.strip() for c in lines[i].strip('|').split('|')]
    rows = {}
    for l in lines[i + 2:]:
        if not l.startswith('|'):
            break
        v = [c.strip().strip('*') for c in l.strip('|').split('|')]
        r = dict(zip(cols, v))
        mean, sd = r['Macro-F1 (fold mean ± sd)'].split(' ± ')
        rows[r['Model']] = dict(f1=float(mean), sd=float(sd), **{k: float(x) for k, x in r.items()
                                if k not in ('Model', 'Macro-F1 (fold mean ± sd)')})
    return rows


NUM = r'([+-]\d+\.\d+)'


def stage3(head):
    sec = section(head)
    lead = re.search(r'Paired fold comparison `(\w+)` − `(\w+)`', sec).groups()
    a = [float(x) for x in re.search(rf'macro-F1 difference: {NUM}, 95 % CI \[{NUM}, {NUM}\]', sec).groups()]
    v = [float(x) for x in re.search(rf'vs single winner {NUM}, 95 % CI \[{NUM}, {NUM}\]', sec).groups()]
    return lead, a, v


CLASSES = {h: [(c.split(': ')[0], int(c.split(': ')[1].replace(',', ''))) for c in
               re.findall(r'\w+: [\d,]*\d', re.search(r'\*\*Classes:\*\* (.*)', section(h)).group(1))] for h in HEADS}
S1 = {h: stage(h, 1) for h in HEADS}
S2 = {h: stage(h, 2) for h in HEADS}
S3 = {h: stage3(h) for h in HEADS}
FINAL = {h: json.loads((ROOT / f'models/wearable/{h}/2.0.0/metrics.json').read_text()) for h in HEADS}
CAL = {h: json.loads((ROOT / f'models/wearable/{h}/2.0.0/calibration.json').read_text()) for h in HEADS}
OOF = {h: FINAL[h]['metrics']['oof_calibrated'] for h in HEADS}
assert sum(len(v) for v in S1.values()) == 34


# ── predictions saved during training ────────────────────────────────────────
JS = {h: json.loads((ROOT / f'data/JSON/{h}.json').read_text(encoding='utf-8')) for h in HEADS}
DF = {h: pd.read_parquet(ROOT / f'data/Parquet/{h}_oof.parquet') for h in HEADS}
Y = {h: DF[h]['y'].to_numpy() for h in HEADS}
KN = {h: len(CLASSES[h]) for h in HEADS}
assert all([c for c, _ in CLASSES[h]] == JS[h]['classes'] for h in HEADS)


def proba(h, col):
    p = np.clip(DF[h][[f'{col}_p{c}' for c in range(KN[h])]].to_numpy(float), 1e-7, 1)
    return p / p.sum(axis=1, keepdims=True)


def cross_fit(h):
    """Cross-fitted calibration as in src/ml/wearable/final/train.py.

    GroupKFold breaks ties between equally sized subjects in a platform-dependent order, so heads with tied
    subjects can differ slightly from the saved metrics (up to 0.001 AUROC, 0.003 macro F1). HR-trust has no ties and matches exactly.
    Saved values are used for every printed score, operating point and binary confusion matrix.
    """
    from scipy.optimize import minimize_scalar
    p, y, out = proba(h, 'winner'), Y[h], np.zeros((len(DF[h]), KN[h]))
    for tr, te in GroupKFold(5).split(p, y, DF[h]['group'].astype(str).to_numpy()):
        if KN[h] == 2:
            q = np.clip(p[:, 1], 1e-6, 1 - 1e-6)
            z = np.log(q / (1 - q))[:, None]
            out[te, 1] = LogisticRegression(C=1e6, max_iter=1000).fit(z[tr], y[tr]).predict_proba(z[te])[:, 1]
            out[te, 0] = 1 - out[te, 1]
        else:
            lp = np.log(p)

            def soft(t, i):
                e = np.exp((lp[i] - lp[i].max(axis=1, keepdims=True)) / t)
                return e / e.sum(axis=1, keepdims=True)
            t = minimize_scalar(lambda t: -np.log(np.clip(soft(t, tr)[np.arange(len(tr)), y[tr]], 1e-300, 1)).mean(),
                                bounds=(.05, 20), method='bounded').x
            out[te] = soft(t, te)
    return out


CALP = {h: cross_fit(h) for h in HEADS}


def auroc(h, p):
    return roc_auc_score(Y[h], p[:, 1]) if KN[h] == 2 else roc_auc_score(Y[h], p, multi_class='ovr', average='macro')


def decide(h, p):
    t = CAL[h]['threshold']
    return (p[:, 1] >= t).astype(int) if KN[h] == 2 else p.argmax(axis=1)


CM = {h: confusion_matrix(Y[h], decide(h, CALP[h])) for h in HEADS}


def verify():
    """Compare every number used in the figures with the prediction files."""
    worst = {}

    def note(k, a, b):
        worst[k] = max(worst.get(k, 0), abs(a - b))
    cols = {'Balanced acc.': 'balanced_accuracy', 'AUROC': 'auroc', 'Sensitivity': 'sensitivity',
            'Specificity': 'specificity', 'Log-loss': 'log_loss', 'ECE': 'ece'}
    for h in HEADS:
        for n, S in ((1, S1), (2, S2)):
            assert set(S[h]) == set(JS[h][f'stage{n}'])
            for m, r in S[h].items():
                j = JS[h][f'stage{n}'][m]
                note('report vs JSON', r['f1'], j['fold_macro_f1']['mean'])
                note('report vs JSON', r['sd'], j['fold_macro_f1']['std'])
                for a, b in cols.items():
                    if a in r:
                        note('report vs JSON', r[a], j['oof_metrics'][b])
                p = proba(h, f's{n}_{m}')
                note('JSON vs predictions: macro F1', j['oof_metrics']['macro_f1'], f1_score(Y[h], p.argmax(1), average='macro'))
                note('JSON vs predictions: AUROC', j['oof_metrics']['auroc'], auroc(h, p))
        note('final metrics vs predictions: AUROC', OOF[h]['auroc'], auroc(h, CALP[h]))
        note('final metrics vs predictions: macro F1', OOF[h]['macro_f1'], f1_score(Y[h], decide(h, CALP[h]), average='macro'))
    for k, v in worst.items():
        print(f'  {k}: largest difference {v:.2g}')
        assert v < (4e-3 if k.startswith('final') else 6e-4), k


def auroc_ci(h, n=1000):
    """95% CI from resampling whole subjects, like the saved macro F1 intervals."""
    _, g = np.unique(DF[h]['group'].astype(str).to_numpy(), return_inverse=True)
    rng, G, vals = np.random.default_rng(42), g.max() + 1, []
    parts = []
    for c in ([1] if KN[h] == 2 else range(KN[h])):
        s = CALP[h][:, c]
        o = np.argsort(s, kind='stable')
        ends = np.flatnonzero(np.r_[np.diff(s[o]) > 0, True])
        parts.append((g[o], Y[h][o] == c, ends))
    for _ in range(n):
        w = np.bincount(rng.integers(0, G, G), minlength=G).astype(float)
        a = []
        for go, pos, ends in parts:
            ww = w[go]
            P, N = np.cumsum(ww * pos)[ends], np.cumsum(ww * ~pos)[ends]
            dp = np.diff(P, prepend=0)
            a.append((dp * (np.r_[0, N[:-1]] + np.diff(N, prepend=0) / 2)).sum() / (P[-1] * N[-1]) if P[-1] * N[-1] else np.nan)
        vals.append(np.mean(a))
    return np.nanpercentile(vals, [2.5, 97.5])


def thin(x, y, n=1500):
    """Keep at most n points, evenly spaced along the curve, so PDFs stay small."""
    if len(x) <= n:
        return x, y
    d = np.r_[0, np.cumsum(np.hypot(np.diff(x), np.diff(y)))]
    i = np.unique(np.r_[0, np.searchsorted(d, np.linspace(0, d[-1], n)).clip(0, len(x) - 1), len(x) - 1])
    return x[i], y[i]


def save(fig, name):
    (OUT / 'png').mkdir(exist_ok=True)
    (OUT / 'pdf').mkdir(exist_ok=True)
    fig.savefig(OUT / 'png' / f'{name}.png', dpi=300, bbox_inches='tight', facecolor='white')
    fig.savefig(OUT / 'pdf' / f'{name}.pdf', bbox_inches='tight', facecolor='white')
    plt.close(fig)


def key(ax, items, **kw):
    hs = [plt.Line2D([], [], color=c, marker=m, ls=ls, lw=2, ms=6) for _, c, m, ls in items]
    return ax.legend(hs, [i[0] for i in items], **kw)


# ── figures ──────────────────────────────────────────────────────────────────
def fig01_tournament():
    fig, axes = plt.subplots(1, 5, figsize=(13, 3), layout='constrained')
    for ax, h in zip(axes, HEADS):
        rows = sorted(S1[h].items(), key=lambda kv: kv[1]['f1'])
        for y, (m, r) in enumerate(rows):
            c = BLUE if m in SERVED[h] else GREY
            ax.errorbar(r['f1'], y, xerr=r['sd'], color=c, marker='o', ms=6, lw=2, capsize=0)
            folds = JS[h]['stage1'][m]['fold_macro_f1']['folds']
            ax.plot(folds, [y - .27] * len(folds), 'o', ms=3, color=c, alpha=.75, mew=0)
            ax.text(1.02, y, f"{r['f1']:.3f}", transform=ax.get_yaxis_transform(), va='center', fontsize=8)
        ax.set_yticks(range(len(rows)), [MNAME[m] for m, _ in rows])
        ax.set_ylim(-.6, 6.6)
        ax.set_title(NAME[h])
        ax.set_xlabel('Macro F1')
        ax.grid(axis='y', visible=False)
    fig.legend([plt.Line2D([], [], color=c, marker='o', lw=2) for c in (BLUE, GREY)] +
               [plt.Line2D([], [], color=INK2, marker='o', ms=3, ls='')],
               ['Used in the final model (mean ± SD)', 'Other candidates (mean ± SD)', 'Each fold'],
               loc='outside lower center', ncols=3)
    save(fig, 'fig01_tournament_macro_f1')


def heat(ax, get, title, fmt='{:.3f}', reverse=False):
    M = np.array([[get(S1[h][m]) if m in S1[h] else np.nan for h in HEADS] for m in MODELS])
    lo, hi = np.nanmin(M, axis=0), np.nanmax(M, axis=0)
    shade = (M - lo) / (hi - lo)          # shaded within each head: heads are different tasks
    shade = 1 - shade if reverse else shade
    ax.imshow(np.ma.masked_invalid(shade), cmap=SEQ, vmin=0, vmax=1.15, aspect='auto')
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            ok = not np.isnan(M[i, j])
            best = ok and shade[i, j] == 1
            ax.text(j, i, fmt.format(M[i, j]) if ok else 'n/a', ha='center', va='center', fontsize=8.5,
                    color='white' if ok and shade[i, j] > .6 else INK, fontweight='bold' if best else 'normal')
    ax.set_xticks(range(5), [NAME[h] for h in HEADS])
    ax.set_yticks(range(len(MODELS)), [MNAME[m] for m in MODELS])
    ax.set_xticks(np.arange(-.5, 5), minor=True)
    ax.set_yticks(np.arange(-.5, len(MODELS)), minor=True)
    ax.grid(False)
    ax.grid(which='minor', color='white', lw=2)
    ax.tick_params(which='minor', length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title(title)


def fig02_heatmap():
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6), layout='constrained')
    heat(ax[0], lambda r: r['AUROC'], 'AUROC')
    heat(ax[1], lambda r: r['Balanced acc.'], 'Balanced accuracy')
    save(fig, 'fig02_auroc_balanced_accuracy')


def fig03_probability_quality():
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6), layout='constrained')
    heat(ax[0], lambda r: r['Log-loss'], 'Log-loss (lower is better)', reverse=True)
    heat(ax[1], lambda r: r['ECE'], 'Expected calibration error (lower is better)', reverse=True)
    save(fig, 'fig03_logloss_calibration_error')


MARK = dict(minirocket='D', cnn1d='o', extratrees='s', xgboost='^', lightgbm='v', mlp='P', logreg='X')


def fig04_cost():
    fig, axes = plt.subplots(2, 5, figsize=(13, 5.4), layout='constrained', sharey='col')
    for j, h in enumerate(HEADS):
        for i, (col, lab) in enumerate([('Latency ms', 'Latency (ms, log scale)'), ('Size KB', 'Model size (KB, log scale)')]):
            ax = axes[i, j]
            for m, r in S1[h].items():
                used = m in SERVED[h]
                ax.plot(r[col], r['f1'], MARK[m], ms=8, color=BLUE if used else '#8a8a8a', mec='white', mew=.8, zorder=3 if used else 2)
            ax.set_xscale('log')
            ax.margins(.12)
            ax.set_xlabel(lab)
            ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
            if i == 0:
                ax.set_title(NAME[h])
        axes[0, 0].set_ylabel('Macro F1')
        axes[1, 0].set_ylabel('Macro F1')
    hs = [plt.Line2D([], [], color='#8a8a8a', marker=MARK[m], ls='', ms=8) for m in MODELS]
    hs.append(plt.Line2D([], [], color=BLUE, marker='o', ls='', ms=8))
    fig.legend(hs, [MNAME[m] for m in MODELS] + ['Blue: used in the final model'], loc='outside lower center', ncols=8)
    save(fig, 'fig04_accuracy_vs_cost')


def fig05_finalists():
    fig, ax = plt.subplots(figsize=(8.5, 3.9), layout='constrained')
    y, ticks = 0, []
    for h in HEADS[::-1]:
        (a, b), d, v = S3[h]
        single = 'cnn1d' if h == 'hr_trust' else a
        for (mid, lo, hi), lab in [(v, f'{NAME[h]}: soft vote − {MNAME[single]}'),
                                   (d, f'{NAME[h]}: {MNAME[a]} − {MNAME[b]}')]:
            c = BLUE if lo > 0 else GREY
            ax.plot([lo, hi], [y, y], color=c, lw=2, solid_capstyle='round')
            ax.plot(mid, y, 'o', ms=7, color=c, mec='white', mew=1)
            ticks.append((y, lab))
            y += 1
        y += .5
    ax.axvline(0, color=INK2, lw=1.2, ls=(0, (5, 3)))
    ax.set_yticks(*zip(*ticks))
    ax.grid(axis='y', visible=False)
    ax.set_xlabel('Difference in macro F1 (95% CI, 1,000 subject-level bootstrap resamples)')
    key(ax, [('CI excludes 0', BLUE, 'o', '-'), ('CI includes 0', GREY, 'o', '-')], loc='lower right')
    save(fig, 'fig05_finalist_differences')


def fig06_final():
    fig, ax = plt.subplots(1, 2, figsize=(10, 2.7), layout='constrained', sharey=True)
    labs = [f"{NAME[h]} ({' + '.join(MNAME[m] for m in SERVED[h])})" for h in HEADS][::-1]
    for y, h in enumerate(HEADS[::-1]):
        o = OOF[h]
        ax[0].plot(o['macro_f1_ci95'], [y, y], color=BLUE, lw=2)
        ax[0].plot(o['macro_f1'], y, 'o', ms=7, color=BLUE, mec='white', mew=1)
        ax[0].text(1.0, y, f"{o['macro_f1']:.3f}", transform=ax[0].get_yaxis_transform(), va='center')
        ax[1].plot(AUC_CI[h], [y, y], color=BLUE, lw=2)
        ax[1].plot(o['auroc'], y, 'o', ms=7, color=BLUE, mec='white', mew=1)
        ax[1].text(1.0, y, f"{o['auroc']:.3f}", transform=ax[1].get_yaxis_transform(), va='center')
    ax[0].set_yticks(range(5), labs)
    ax[0].set_ylim(-.5, 4.5)
    ax[0].set_title('Macro F1 with 95% CI')
    ax[1].set_title('AUROC with 95% CI')
    for a in ax:
        a.set_xlim(.7, 1.0)
        a.grid(axis='y', visible=False)
    save(fig, 'fig06_final_models')


def fig07_per_class():
    fig, ax = plt.subplots(figsize=(7.5, 3.8), layout='constrained')
    y, ticks = 0, []
    for h in HEADS[::-1]:
        for c, _ in CLASSES[h][::-1]:
            v = OOF[h][f'f1_{c}']
            ax.barh(y, v, height=.62, color=BLUE)
            ax.text(v + .01, y, f'{v:.3f}', va='center', fontsize=8.5)
            ticks.append((y, f"{NAME[h]}: {c.replace('_', ' ')}"))
            y += 1
        y += .5
    ax.set_yticks(*zip(*ticks))
    ax.set_xlim(0, 1.08)
    ax.set_xticks(np.arange(0, 1.01, .2))
    ax.set_xlabel('F1 score')
    ax.grid(axis='y', visible=False)
    save(fig, 'fig07_per_class_f1')


def fig08_datasets():
    fig, ax = plt.subplots(figsize=(8, 4.6), layout='constrained')
    y, ticks = 0, []
    for h in HEADS[::-1]:
        m = FINAL[h]['metrics']
        rows = [(d, r, False) for d, r in m['per_dataset'].items()]
        if 'external' in m:
            rows.append((m['external']['datasets'][0], m['external'], True))
        for d, r, ext in rows[::-1]:
            c = ORANGE if ext else BLUE
            ax.plot(r['macro_f1_ci95'], [y, y], color=c, lw=2)
            ax.plot(r['macro_f1'], y, 'D' if ext else 'o', ms=7, color=c, mec='white', mew=1)
            ax.text(1.01, y, f"{r['macro_f1']:.3f}", transform=ax.get_yaxis_transform(), va='center', fontsize=8.5)
            ticks.append((y, f'{NAME[h]}: {DNAME[d]}'))
            y += 1
        y += .5
    ax.set_yticks(*zip(*ticks))
    ax.set_xlim(.4, 1)
    ax.set_xlabel('Macro F1 with 95% CI (subject bootstrap)')
    ax.grid(axis='y', visible=False)
    fig.legend([plt.Line2D([], [], color=BLUE, marker='o', lw=2), plt.Line2D([], [], color=ORANGE, marker='D', lw=2)],
               ['Cross-validation, unseen subjects', 'External dataset, never used in training'],
               loc='outside lower center', ncols=2)
    save(fig, 'fig08_per_dataset_external')


def curve(h, k):
    return np.array([c[k] for c in FINAL[h]['threshold_curve']])


def op(h):
    """Saved operating point of the served model."""
    return OOF[h]['sensitivity'], OOF[h]['specificity'], OOF[h]['ppv']


CCOL = [BLUE, ORANGE, AQUA]
CLS = ['-', (0, (6, 2)), (0, (1.5, 1.2))]


def fig09_roc():
    fig, axes = plt.subplots(1, 5, figsize=(15, 3.7), layout='constrained')
    for ax, h in zip(axes, HEADS):
        ax.plot([0, 1], [0, 1], color=INK2, lw=1.2, ls=(0, (5, 3)))
        if KN[h] == 2:
            x, y, _ = roc_curve(Y[h], CALP[h][:, 1])
            ax.plot(*thin(x, y), color=BLUE, lw=2)
            ax.plot(1 - OOF[h]['specificity'], OOF[h]['sensitivity'], 'D', ms=8, color=ORANGE, mec='white', mew=1)
            txt = f"AUROC {OOF[h]['auroc']:.3f}\n({AUC_CI[h][0]:.3f}–{AUC_CI[h][1]:.3f})\nthreshold {CAL[h]['threshold']:.2f}"
            ax.text(.97, .05, txt, ha='right', va='bottom', transform=ax.transAxes, fontsize=8.5)
        else:
            for c, (name, _) in enumerate(CLASSES[h]):
                x, y, _ = roc_curve(Y[h] == c, CALP[h][:, c])
                ax.plot(*thin(x, y), color=CCOL[c], ls=CLS[c], lw=2, label=f'{name} {roc_auc_score(Y[h] == c, CALP[h][:, c]):.3f}')
            ax.legend(loc='lower right', fontsize=8, title=f"Macro AUROC {OOF[h]['auroc']:.3f}", title_fontsize=8.5)
        ax.set(xlim=(-.02, 1.02), ylim=(-.02, 1.02), xlabel='1 − specificity', aspect='equal')
        ax.set_title(NAME[h] + (' (one class vs rest)' if KN[h] > 2 else ''))
    axes[0].set_ylabel('Sensitivity')
    fig.legend([plt.Line2D([], [], color=BLUE, lw=2), plt.Line2D([], [], color=ORANGE, marker='D', ls=''),
                plt.Line2D([], [], color=INK2, ls=(0, (5, 3)), lw=1.2)],
               ['Final model', 'Operating point', 'Chance'], loc='outside lower center', ncols=3)
    save(fig, 'fig09_roc_final_models')


def fig10_pr():
    fig, axes = plt.subplots(1, 5, figsize=(15, 3.7), layout='constrained')
    for ax, h in zip(axes, HEADS):
        for c in ([1] if KN[h] == 2 else range(KN[h])):
            t, p = Y[h] == c, CALP[h][:, c]
            pr, rc, _ = precision_recall_curve(t, p)
            i = 0 if KN[h] == 2 else c
            ax.plot(*thin(rc[:-1], pr[:-1]), color=CCOL[i], ls=CLS[i], lw=2,
                    label=f"{CLASSES[h][c][0].replace('_', ' ')}: AP {average_precision_score(t, p):.3f}, prevalence {t.mean():.3f}")
            ax.axhline(t.mean(), color=CCOL[i] if KN[h] > 2 else INK2, lw=1, ls=(0, (5, 3)))
        if KN[h] == 2:
            ax.plot(OOF[h]['sensitivity'], OOF[h]['ppv'], 'D', ms=8, color=ORANGE, mec='white', mew=1)
        ax.set(xlim=(-.02, 1.02), ylim=(-.02, 1.04), xlabel='Recall (sensitivity)', aspect='equal')
        ax.set_title(NAME[h])
        ax.legend(loc='upper center', bbox_to_anchor=(.5, -.2), fontsize=7.5)
    axes[0].set_ylabel('Precision (PPV)')
    save(fig, 'fig10_precision_recall_final_models')


# Fixed colour and line style for each model
MCOL = dict(minirocket='#257de0', cnn1d='#f47230', extratrees='#00b894', xgboost='#f2a600', lightgbm='#ee7fac',
            mlp='#008a17', logreg='#6a4ce2')
MLS = dict(minirocket='-', cnn1d='-', extratrees='-', xgboost=(0, (6, 2)), lightgbm=(0, (6, 2)), mlp=(0, (1.5, 1.2)),
           logreg=(0, (1.5, 1.2)))


def macro_roc(h, p):
    """Macro average of the one-vs-rest curves; its area is the saved macro AUROC."""
    if KN[h] == 2:
        x, y, _ = roc_curve(Y[h], p[:, 1])
        return x, y
    cs = [roc_curve(Y[h] == c, p[:, c])[:2] for c in range(KN[h])]
    grid = np.unique(np.concatenate([x for x, _ in cs]))
    return np.r_[0, grid], np.r_[0, np.mean([np.interp(grid, x, y) for x, y in cs], axis=0)]


def macro_pr(h, p):
    if KN[h] == 2:
        pr, rc, _ = precision_recall_curve(Y[h], p[:, 1])
        return rc[:-1], pr[:-1], average_precision_score(Y[h], p[:, 1])
    grid, out, ap = np.linspace(0, 1, 1001), [], []
    for c in range(KN[h]):
        pr, rc, _ = precision_recall_curve(Y[h] == c, p[:, c])
        out.append(np.interp(grid, rc[::-1], pr[::-1]))
        ap.append(average_precision_score(Y[h] == c, p[:, c]))
    return grid, np.mean(out, axis=0), np.mean(ap)


def all_models(kind):
    roc = kind == 'roc'
    fig, grid = plt.subplots(1 + roc, 5, figsize=(15.5, 4.7 + 3.1 * roc), layout='constrained', squeeze=False)
    axes, zoom = grid[-1], grid[0]          # ROC: top row magnifies the top-left corner
    for ax, zx, h in zip(axes, zoom, HEADS):
        items = []
        for m in S1[h]:
            p = proba(h, f's1_{m}')
            if kind == 'roc':
                (x, y), v = macro_roc(h, p), JS[h]['stage1'][m]['oof_metrics']['auroc']
            else:
                x, y, v = macro_pr(h, p)
            items.append((v, m, *thin(x, y)))
        for v, m, x, y in sorted(items, key=lambda i: i[0]):
            ax.plot(x, y, color=MCOL[m], ls=MLS[m], lw=1.7)
            if roc:
                zx.plot(x, y, color=MCOL[m], ls=MLS[m], lw=1.7)
        items.sort(key=lambda i: -i[0])
        ax.legend([plt.Line2D([], [], color=MCOL[m], ls=MLS[m], lw=2) for _, m, *_ in items],
                  [f'{MNAME[m]}  {v:.3f}' for v, m, *_ in items], loc='upper center', bbox_to_anchor=(.5, -.18),
                  fontsize=8.5, title='AUROC' if kind == 'roc' else 'Average precision', title_fontsize=8.5)
        if kind == 'roc':
            ax.plot([0, 1], [0, 1], color=INK2, lw=1, ls=(0, (5, 3)))
        ax.set(xlim=(-.02, 1.02), ylim=(-.02, 1.02), aspect='equal',
               xlabel='1 − specificity' if kind == 'roc' else 'Recall (sensitivity)')
        if roc:
            lim = {'fall': (.05, .9), 'hr_trust': (.4, .5)}.get(h, (.3, .6))
            zx.set(xlim=(0, lim[0]), ylim=(lim[1], 1.002))
        zx.set_title(NAME[h] + (' (macro average)' if KN[h] > 2 else '') + (', zoomed' if roc else ''))
    if roc:
        zoom[0].set_ylabel('Sensitivity')
    axes[0].set_ylabel('Sensitivity' if kind == 'roc' else 'Precision (PPV)')
    return fig


def fig15_roc_all():
    save(all_models('roc'), 'fig15_roc_all_candidates')


def fig16_pr_all():
    save(all_models('pr'), 'fig16_precision_recall_all_candidates')


def fig17_reliability():
    fig, axes = plt.subplots(2, 5, figsize=(15, 5), layout='constrained', height_ratios=[3, 1], sharex='col')
    edges = np.linspace(0, 1, 11)
    for j, h in enumerate(HEADS):
        ax, hx = axes[:, j]
        ax.plot([0, 1], [0, 1], color=INK2, lw=1.2, ls=(0, (5, 3)))
        for p, c, mk in ((proba(h, 'winner'), GREY, 's'), (CALP[h], BLUE, 'o')):
            # binary: probability of the positive class; activity: probability of the predicted class
            q, t = (p[:, 1], Y[h] == 1) if KN[h] == 2 else (p.max(1), p.argmax(1) == Y[h])
            b = np.clip(np.digitize(q, edges) - 1, 0, 9)
            n = np.bincount(b, minlength=10)
            ok = n >= 30
            ax.plot((np.bincount(b, q, 10)[ok] / n[ok]), (np.bincount(b, t, 10)[ok] / n[ok]), color=c, marker=mk, ms=6, lw=2,
                    mec='white', mew=.8)
        hx.bar(edges[:-1] + .05, n, width=.085, color=BLUE)
        hx.set_yscale('log')
        hx.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        hx.set_ylim(10 ** np.floor(np.log10(n[n > 0].min())), 10 ** np.ceil(np.log10(n.max())))
        ax.set(xlim=(0, 1), ylim=(0, 1))
        hx.set_xlabel('Predicted probability' + (' of predicted class' if KN[h] > 2 else ''))
        ax.set_title(NAME[h])
    axes[0, 0].set_ylabel('Observed frequency')
    axes[1, 0].set_ylabel('Windows (log)')
    fig.legend([plt.Line2D([], [], color=GREY, marker='s', lw=2), plt.Line2D([], [], color=BLUE, marker='o', lw=2),
                plt.Line2D([], [], color=INK2, ls=(0, (5, 3)), lw=1.2)],
               ['Before calibration', 'After calibration', 'Perfect calibration'], loc='outside lower center', ncols=3)
    save(fig, 'fig17_reliability_diagrams')


def counts(sens, spec, neg, pos):
    tp, tn = sens * pos, spec * neg
    assert abs(tp - round(tp)) < 1e-3 and abs(tn - round(tn)) < 1e-3, (tp, tn)
    tp, tn = round(tp), round(tn)
    return np.array([[tn, neg - tn], [pos - tp, tp]])


def external_counts(h):
    """Class totals follow exactly from the saved sensitivity, specificity, PPV and window count."""
    r = FINAL[h]['metrics']['external']
    n = int(re.search(r'### External test — \w+ \(([\d,]+) windows', section(h)).group(1).replace(',', ''))
    s, q, p = r['sensitivity'], 1 - r['specificity'], r['ppv']
    pos = p * q * n / (s * (1 - p) + p * q)
    assert abs(pos - round(pos)) < 1e-2, pos
    return counts(s, r['specificity'], n - round(pos), round(pos))


def check_cm(cm, r):
    (tn, fp), (fn, tp) = cm
    f1 = (2 * tp / (2 * tp + fp + fn) + 2 * tn / (2 * tn + fp + fn)) / 2
    assert abs(f1 - r['macro_f1']) < 1e-6 and abs(tp / (tp + fp) - r['ppv']) < 1e-6


CMS = {h: counts(OOF[h]['sensitivity'], OOF[h]['specificity'], CLASSES[h][0][1], CLASSES[h][1][1])
       for h in ('stress', 'fall', 'hr_trust', 'rhythm')}
EXT_CMS = {h: external_counts(h) for h in ('stress', 'fall')}
for _h, _cm in CMS.items():
    check_cm(_cm, OOF[_h])
    assert (abs(_cm - CM[_h]) / _cm.sum(axis=1, keepdims=True)).max() < .01, (_h, _cm, CM[_h])
for _h, _cm in EXT_CMS.items():
    check_cm(_cm, FINAL[_h]['metrics']['external'])


def fig11_confusion():
    fig, axes = plt.subplots(2, 4, figsize=(13.5, 6.6), layout='constrained')
    items = [(h, CMS.get(h, CM[h]), NAME[h]) for h in HEADS] + [('stress', EXT_CMS['stress'], 'Stress, external (Stress-Predict)'),
                                                       ('fall', EXT_CMS['fall'], 'Fall, external (HIFD)')]
    for ax, (h, cm, title) in zip(axes.flat, items):
        frac = cm / cm.sum(axis=1, keepdims=True)
        ax.imshow(frac, cmap=SEQ, vmin=0, vmax=1.1)
        k = len(cm)
        for i in range(k):
            for j in range(k):
                ax.text(j, i, f'{cm[i, j]:,}\n{frac[i, j]:.1%}', ha='center', va='center',
                        color='white' if frac[i, j] > .5 else INK)
        labs = [c.replace('_', ' ') for c, _ in CLASSES[h]]
        ax.set_xticks(range(k), labs)
        ax.set_yticks(range(k), labs, rotation=90, va='center')
        ax.set_xlabel('Predicted')
        ax.set_ylabel('Actual')
        ax.set_title(title)
        ax.grid(False)
        for s in ax.spines.values():
            s.set_visible(False)
    axes.flat[-1].set_visible(False)
    save(fig, 'fig11_confusion_matrices')


def fig12_thresholds():
    fig, axes = plt.subplots(1, 3, figsize=(11.5, 3.5), layout='constrained', sharey=True)
    ser = [('Sensitivity', 'sensitivity', BLUE, '-'), ('Specificity', 'specificity', ORANGE, (0, (6, 2))),
           ('Macro F1', 'macro_f1', AQUA, (0, (1.5, 1.2)))]
    for ax, h in zip(axes, ['stress', 'hr_trust', 'rhythm']):
        for _, k, c, ls in ser:
            ax.plot(curve(h, 'threshold'), curve(h, k), color=c, lw=2, ls=ls)
        t = CAL[h]['threshold']
        ax.axvline(t, color=INK2, lw=1.2, ls=(0, (5, 3)))
        ax.text(t + .015, .02, f'Chosen {t:.2f}', fontsize=8.5, color=INK2)
        ax.set(xlim=(0, 1), ylim=(0, 1.03), xlabel='Decision threshold')
        ax.set_title(NAME[h])
    axes[0].set_ylabel('Score')
    fig.legend([plt.Line2D([], [], color=c, ls=ls, lw=2) for *_, c, ls in ser], [s[0] for s in ser],
               loc='outside lower center', ncols=3)
    save(fig, 'fig12_threshold_curves')


def fig13_fall():
    fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.5), layout='constrained')
    t, th = curve('fall', 'threshold'), CAL['fall']['threshold']
    ax[0].plot(t, curve('fall', 'oof_fall_event_sensitivity'), color=BLUE, lw=2)
    ax[0].plot(t, curve('fall', 'sensitivity'), color=ORANGE, lw=2, ls=(0, (6, 2)))
    ax[0].set(ylim=(0, 1), ylabel='Sensitivity', xlabel='Decision threshold')
    ax[0].set_title('Falls detected')
    key(ax[0], [('Per fall trial', BLUE, '', '-'), ('Per window', ORANGE, '', '--')], loc='lower center', bbox_to_anchor=(.5, -.42), ncols=2)
    ax[1].plot(t, curve('fall', 'oof_daily_false_alarms_per_8h'), color=BLUE, lw=2)
    held = FINAL['fall']['metrics']['heldout_daily_life']
    hx = [c['threshold'] for c in held['curve']] + [th]
    hy = [c['false_alarms_per_8h'] for c in held['curve']] + [held['false_alarms_per_8h']]
    o = np.argsort(hx)
    ax[1].plot(np.array(hx)[o], np.array(hy)[o], color=ORANGE, marker='D', ms=6, lw=2, ls=(0, (6, 2)))
    ax[1].set(ylim=(0, None), ylabel='False alarms per 8 h', xlabel='Decision threshold')
    ax[1].set_title('False alarms in daily life')
    key(ax[1], [('Cross-validation', BLUE, '', '-'), ('55 held-out people, 1,403 h', ORANGE, 'D', '--')], loc='lower center', bbox_to_anchor=(.5, -.42), ncols=2)
    for a, yy in zip(ax, (.93, .93)):
        a.axvline(th, color=INK2, lw=1.2, ls=(0, (5, 3)))
        a.text(th + .01, yy, f'Chosen {th:.2f}', transform=a.get_xaxis_transform(), fontsize=8.5, color=INK2)
        a.set_xlim(.29, 1.0)
    save(fig, 'fig13_fall_operating_point')


def fig14_calibration():
    fig, ax = plt.subplots(figsize=(7, 2.8), layout='constrained')
    for y, h in enumerate(HEADS[::-1]):
        c = CAL[h]['calibration']
        a, b = c['oof_ece_before'], c['oof_ece_after_crossfit']
        ax.plot([a, b], [y, y], color=GRID, lw=3, zorder=1)
        ax.plot(a, y, 'o', ms=8, color=GREY, mec='white', mew=1)
        ax.plot(b, y, 'o', ms=8, color=BLUE, mec='white', mew=1)
        ax.text(a + .0006, y, f'{a:.4f}', va='center', fontsize=8.5)
        ax.text(b - .0006, y, f'{b:.4f}', va='center', ha='right', fontsize=8.5)
    ax.set_yticks(range(5), [NAME[h] for h in HEADS[::-1]])
    ax.set(xlim=(-.0025, .026), ylim=(-.5, 4.5), xlabel='Expected calibration error (lower is better)')
    ax.set_xticks(np.arange(0, .026, .005))
    ax.grid(axis='y', visible=False)
    fig.legend([plt.Line2D([], [], color=c, marker='o', ls='') for c in (GREY, BLUE)],
               ['Before calibration', 'After calibration'], loc='outside lower center', ncols=2)
    save(fig, 'fig14_calibration')


# ── tables ───────────────────────────────────────────────────────────────────
def ci(r, k='macro_f1'):
    return f"{r[k]:.3f} ({r[k + '_ci95'][0]:.3f}–{r[k + '_ci95'][1]:.3f})"


def opt(r, k):
    return f'{r[k]:.3f}' if k in r else '–'


def ap(h, n, m):
    saved = JS[h][f'stage{n}'][m]['oof_metrics'].get('auprc')
    return saved if saved is not None else macro_pr(h, proba(h, f's{n}_{m}'))[2]


def tables():
    t = {}
    head = ['Head', 'Model', 'Macro F1 (mean ± SD)', 'Balanced acc.', 'AUROC', 'AP', 'Sensitivity', 'Specificity', 'Log-loss',
            'ECE', 'Fit (s/fold)', 'Latency (ms)', 'Size (KB)']

    def trow(h, m, r, n):
        return [NAME[h], MNAME[m], f"{r['f1']:.3f} ± {r['sd']:.3f}", opt(r, 'Balanced acc.'), opt(r, 'AUROC'), f'{ap(h, n, m):.3f}',
                opt(r, 'Sensitivity'), opt(r, 'Specificity'), opt(r, 'Log-loss'), opt(r, 'ECE'), f"{r['Fit s/fold']:.1f}",
                f"{r['Latency ms']:.2f}", f"{r['Size KB']:.0f}"]
    t['table1_final_models'] = ('Final model for each head, out-of-fold on unseen subjects after calibration.',
        ['Head', 'Model', 'Windows', 'Macro F1 (95% CI)', 'AUROC (95% CI)', 'Sensitivity', 'Specificity', 'PPV', 'ECE', 'Threshold'],
        [[NAME[h], ' + '.join(MNAME[m] for m in SERVED[h]), f'{sum(n for _, n in CLASSES[h]):,}', ci(OOF[h]),
          f"{OOF[h]['auroc']:.3f} ({AUC_CI[h][0]:.3f}–{AUC_CI[h][1]:.3f})",
          opt(OOF[h], 'sensitivity'), opt(OOF[h], 'specificity'), opt(OOF[h], 'ppv'), opt(OOF[h], 'ece'),
          f"{CAL[h]['threshold']:.2f}" if isinstance(CAL[h]['threshold'], float) else 'argmax'] for h in HEADS])
    t['table2_tournament_stage1'] = ('Stage 1: all candidates with default settings, 5-fold cross-validation by subject, threshold 0.5.',
        head, [trow(h, m, r, 1) for h in HEADS for m, r in S1[h].items()])
    t['table3_tournament_stage2'] = ('Stage 2: the two finalists of each head after nested tuning.',
        head, [trow(h, m, r, 2) for h in HEADS for m, r in S2[h].items()])
    rows = []
    for h in HEADS:
        m = FINAL[h]['metrics']
        for d, r, e in [(d, r, 'Cross-validation') for d, r in m['per_dataset'].items()] + (
                [(m['external']['datasets'][0], m['external'], 'External')] if 'external' in m else []):
            rows.append([NAME[h], DNAME[d], e, ci(r), opt(r, 'auroc'), opt(r, 'sensitivity'), opt(r, 'specificity')])
    t['table4_per_dataset_external'] = ('Final models per dataset, and on external datasets never used in training.',
        ['Head', 'Dataset', 'Test type', 'Macro F1 (95% CI)', 'AUROC', 'Sensitivity', 'Specificity'], rows)

    t['table5_confusion_counts'] = ('Confusion counts of every binary candidate at Stage 1, threshold 0.5.',
        ['Head', 'Model', 'True positives', 'False positives', 'False negatives', 'True negatives'],
        [[NAME[h], MNAME[m], *(f'{v:,}' for v in (c[1, 1], c[0, 1], c[1, 0], c[0, 0]))] for h in HEADS if KN[h] == 2
         for m in S1[h] for c in [confusion_matrix(Y[h], proba(h, f's1_{m}').argmax(1))]])
    rows = []
    for h in HEADS:
        for m, r in JS[h]['stage1'].items():
            rows.append([NAME[h], MNAME[m], *(f'{v:.3f}' for v in r['fold_macro_f1']['folds'])])
    t['table6_fold_scores'] = ('Macro F1 of every candidate in each Stage 1 fold.',
        ['Head', 'Model', 'Fold 1', 'Fold 2', 'Fold 3', 'Fold 4', 'Fold 5'], rows)

    (OUT / 'tables').mkdir(exist_ok=True)
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Pt
    doc = Document()
    s = doc.sections[0]
    s.orientation, s.page_width, s.page_height = WD_ORIENT.LANDSCAPE, s.page_height, s.page_width
    tex = ['% Needs \\usepackage{booktabs}']
    esc = lambda x: x.replace('%', '\\%').replace('±', '$\\pm$').replace('–', '--')
    for name, (cap, cols, rs) in t.items():
        with open(OUT / 'tables' / f'{name}.csv', 'w', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerows([cols] + rs)
        tex += ['', '\\begin{table*}[t]\\centering\\footnotesize', f'\\caption{{{esc(cap)}}}\\label{{tab:{name}}}',
                f"\\begin{{tabular}}{{{'l' * len(cols)}}}", '\\toprule', ' & '.join(map(esc, cols)) + ' \\\\', '\\midrule',
                *[' & '.join(map(esc, r)) + ' \\\\' for r in rs], '\\bottomrule', '\\end{tabular}', '\\end{table*}']
        doc.add_paragraph(f'Table {name[5]}. {cap}').runs[0].bold = True
        tb = doc.add_table(rows=0, cols=len(cols), style='Light Grid Accent 1')
        for r in [cols] + rs:
            for cell, v in zip(tb.add_row().cells, r):
                run = cell.paragraphs[0].add_run(v)
                run.font.size = Pt(8)
        doc.add_paragraph()
    (OUT / 'tables' / 'tables.tex').write_text('\n'.join(tex), encoding='utf-8')
    doc.save(OUT / 'tables' / 'tables.docx')


if __name__ == '__main__':
    verify()
    AUC_CI = {h: auroc_ci(h) for h in HEADS}
    print({h: v.round(4).tolist() for h, v in AUC_CI.items()})
    print('activity', CM['activity'].tolist())
    for name, fn in list(globals().items()):
        if name.startswith('fig') and callable(fn):
            fn()
            print('ok', name)
    tables()
    for k, v in {**CMS, **{f'{k} external': v for k, v in EXT_CMS.items()}}.items():
        print(k, v.tolist())
