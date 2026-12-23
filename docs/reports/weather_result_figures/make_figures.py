"""Draw the weather result figures and tables from saved results. No model is run here and nothing is simulated.

Sources:
  models/weather/1.0.0/metrics.json   the stored backtest (test year 24 Oct 2025 - 24 Oct 2026)
  results.json                        written by evaluate.py: weather after the training data, and the agencies' rain
Run from anywhere:  python docs/reports/weather_result_figures/make_figures.py
Needs matplotlib, numpy and python-docx.
"""
import csv
import json
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
M = json.loads((ROOT / 'models/weather/1.0.0/metrics.json').read_text())
R = json.loads((OUT / 'results.json').read_text(encoding='utf-8'))

# Same look as docs/reports/result_figures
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

VARS = ['temp', 'rh', 'rain', 'wind', 'pres']
NAME = dict(temp='Temperature', rh='Humidity', rain='Rain', wind='Wind', pres='Pressure')
UNIT = dict(temp='°C', rh='%', rain='mm/h', wind='m/s', pres='hPa')
BANDS = ['1-3', '4-6', '7-12', '13-24', '25-48']
CANDS = ['persistence', 'seasonal_naive', 'climatology', 'lgbm', 'gru', 'blend']
CNAME = dict(persistence='Persistence', seasonal_naive='Same hour yesterday', climatology='Climatology', lgbm='LightGBM',
             gru='GRU', blend='Blend')
INPUT = dict(live='Trident’s real input (ECMWF IFS)', gfs='NOAA GFS input', era5='ERA5 input')
T, BAND, CHOSEN, EV = M['test'], M['band_summary_test'], M['chosen'], M['rain_events_test']
HRS = np.arange(1, 49)
TICKS = [1, 6, 12, 24, 36, 48]
dash = lambda s: s.replace('-', '–')


def verify():
    """The figures must agree with each other's sources."""
    hs = {b: np.arange(int(b.split('-')[0]) - 1, int(b.split('-')[1])) for b in BANDS}
    for v in VARS:
        for b in BANDS:
            c = CHOSEN[v][b]
            for k in ('mae', 'pinball', 'coverage_80'):
                assert abs(np.mean(np.array(T['chosen'][v][k])[hs[b]]) - BAND[v][b]['chosen'][k]) < 1e-9, (v, b, k)
                assert abs(BAND[v][b][c][k] - BAND[v][b]['chosen'][k]) < 1e-9, (v, b, c, k)
            assert min(BAND[v][b][x]['pinball'] for x in CANDS[:3]) > max(BAND[v][b][x]['pinball'] for x in CANDS[3:])
        for i in INPUT:
            x = R[i]['variables'][v]
            assert abs(np.mean(x['after']['mae']) / np.mean(x['before']['mae']) - 1 - x['mae_change']) < 1e-3, (i, v)
    for k, a in R['agencies_test_year'].items():
        assert a['all_observed'] == EV['acc24'][k]['p90']['observed_events']
    assert all(d == 0 for d in R['mean_difference']['live'].values())
    print('sources agree')


def save(fig, name):
    for d in ('png', 'pdf'):
        (OUT / d).mkdir(exist_ok=True)
        fig.savefig(OUT / d / f'{name}.{d}', dpi=300, bbox_inches='tight', facecolor='white')
    plt.close(fig)


def panels(draw, name, legend, ylabel=None, h=3.0, share=False, variables=VARS, xlabel='Hours ahead'):
    fig, axes = plt.subplots(1, len(variables), figsize=(2.6 * len(variables), h), layout='constrained', sharey=share)
    for ax, v in zip(axes, variables):
        draw(ax, v)
        ax.set_title(NAME[v] if share else f'{NAME[v]} ({UNIT[v]})')
        ax.set_xlabel(xlabel)
        ax.set_xticks(TICKS)
        ax.set_xlim(0, 49)
    axes[0].set_ylabel(ylabel or '')
    fig.legend([plt.Line2D([], [], color=c, ls=ls, lw=2) for _, c, ls in legend], [x[0] for x in legend],
               loc='outside lower center', ncols=len(legend))
    save(fig, name)


# ── stored backtest ──────────────────────────────────────────────────────────
def fig01_error_by_horizon():
    def draw(ax, v):
        r = T['chosen'][v]
        ax.plot(HRS, r['mae_persistence'], color=GREY, lw=2, ls=':')
        ax.plot(HRS, r['mae_seasonal_naive'], color=ORANGE, lw=2, ls='--')
        ax.plot(HRS, r['mae'], color=BLUE, lw=2)
        ax.set_ylim(0)
    panels(draw, 'fig01_error_by_horizon', [('Trident model', BLUE, '-'), ('Same hour yesterday', ORANGE, '--'),
                                            ('Persistence (no change)', GREY, ':')], 'Mean absolute error')


def fig02_candidates():
    fig, axes = plt.subplots(1, 5, figsize=(14, 3.4), layout='constrained', sharey=True)
    for ax, v in zip(axes, VARS):
        P = np.array([[BAND[v][b][c]['pinball'] for b in BANDS] for c in CANDS])
        lo, hi = P.min(0), P.max(0)
        S = 1 - (P - lo) / (hi - lo)
        ax.imshow(S, cmap=SEQ, vmin=0, vmax=1.15, aspect='auto')
        for i, c in enumerate(CANDS):
            for j, b in enumerate(BANDS):
                ax.text(j, i, f'{P[i, j]:.3f}' if v != 'rh' else f'{P[i, j]:.2f}', ha='center', va='center', fontsize=8,
                        color='white' if S[i, j] > .6 else INK, fontweight='bold' if P[i, j] == lo[j] else 'normal')
                if CHOSEN[v][b] == c:
                    ax.add_patch(plt.Rectangle((j - .43, i - .4), .86, .8, fill=False, ec=ORANGE, lw=2))
        ax.set_xticks(range(5), [dash(b) for b in BANDS])
        ax.set_yticks(range(6), [CNAME[c] for c in CANDS])
        ax.grid(False)
        ax.set_xticks(np.arange(-.5, 5), minor=True)
        ax.set_yticks(np.arange(-.5, 6), minor=True)
        ax.grid(which='minor', color='white', lw=2)
        ax.tick_params(which='minor', length=0)
        for s in ax.spines.values():
            s.set_visible(False)
        ax.set_title(f'{NAME[v]} ({UNIT[v]})')
        ax.set_xlabel('Hours ahead')
    fig.legend([plt.Rectangle((0, 0), 1, 1, fill=False, ec=ORANGE, lw=2)], ['Model used by Trident (chosen before the test year)'],
               loc='outside lower center')
    save(fig, 'fig02_candidate_pinball')


def fig03_coverage():
    def draw(ax, v):
        ax.axhline(80, color=INK2, lw=1, ls='--')
        ax.plot(HRS, 100 * np.array(T['chosen'][v]['coverage_80_uncalibrated']), color=ORANGE, lw=2, ls='--')
        ax.plot(HRS, 100 * np.array(T['chosen'][v]['coverage_80']), color=BLUE, lw=2)
        ax.set_ylim(50, 100)
    panels(draw, 'fig03_interval_coverage', [('After calibration', BLUE, '-'), ('Before calibration', ORANGE, '--'),
                                             ('Target 80%', INK2, '--')], 'Observations inside the\n80% range (%)', share=True)


def bars(ax, rows, colors=(BLUE, GREY, ORANGE)):
    """Hits, misses and false alarms as three separate counts per rule."""
    n = len(rows)
    for k, (key, c) in enumerate(zip(('hits', 'misses', 'fa'), colors)):
        y = np.arange(n)[::-1] + (1 - k) * .27
        x = [r[key] for _, r in rows]
        ax.barh(y, x, .24, color=c)
        for yy, xx in zip(y, x):
            ax.text(xx + .4, yy, str(xx), va='center', fontsize=8)
    ax.set_yticks(np.arange(n)[::-1], [name for name, _ in rows])
    ax.grid(axis='y', visible=False)


def tri(r):
    obs, fc = r.get('observed_events', r.get('observed')), r.get('forecast_events', r.get('forecast'))
    return dict(hits=r['hits'], misses=obs - r['hits'], fa=fc - r['hits'])


def bar_legend(fig):
    fig.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in (BLUE, GREY, ORANGE)], ['Caught', 'Missed', 'False alarm'],
               loc='outside lower center', ncols=3)


WINDOWS = {'next_1-24h': 'Next 24 hours', 'next_25-48h': '25 to 48 hours ahead'}


def fig04_heavy_rain():
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), layout='constrained', sharex=True, sharey=True)
    for ax, (k, title) in zip(axes, WINDOWS.items()):
        s = R['agencies_test_year'][k]['scores']
        bars(ax, [('Trident model\n(high estimate, p90)', tri(EV['acc24'][k]['p90'])), ('Trident model\n(middle estimate, p50)', tri(EV['acc24'][k]['p50'])),
                  ('Agencies: any\nexpects heavy rain', tri(s['Rule: watch or warning'])), ('Agencies:\nwarning level', tri(s['Rule: warning']))])
        ax.set_title(title)
        ax.set_xlabel('Forecasts')
        ax.set_xlim(0, 40)
    bar_legend(fig)
    save(fig, 'fig04_heavy_rain_24h')


def fig05_hourly_rain():
    fig, ax = plt.subplots(figsize=(7, 3.6), layout='constrained')
    rows = [(f'{dash(b)} h ahead', tri(EV['hourly'][b]['p90'])) for b in BANDS]
    bars(ax, rows)
    ax.set_xlabel('Forecast hours')
    ax.set_xlim(0, 240)
    bar_legend(fig)
    save(fig, 'fig05_heavy_hourly_rain')


def fig06_training():
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), layout='constrained', sharey=True)
    for ax, (k, t) in zip(axes, (('backtest', 'Backtest model'), ('final', 'Final model'))):
        h = M['gru_history'][k]
        e = [x['epoch'] for x in h]
        ax.plot(e, [x['train_pinball'] for x in h], color=BLUE, lw=2, marker='o', ms=5)
        ax.plot(e, [x['val_pinball'] for x in h], color=ORANGE, lw=2, ls='--', marker='s', ms=5)
        ax.set_title(t)
        ax.set_xlabel('Epoch')
        ax.set_xticks(e)
        ax.set_ylim(0, .42)
    axes[0].set_ylabel('Pinball loss (scaled)')
    fig.legend([plt.Line2D([], [], color=BLUE, lw=2, marker='o'), plt.Line2D([], [], color=ORANGE, lw=2, ls='--', marker='s')],
               ['Training', 'Validation'], loc='outside lower center', ncols=2)
    save(fig, 'fig06_gru_training')


# ── weather after the training data ──────────────────────────────────────────
def fig07_new_weather():
    def draw(ax, v):
        r = R['live']['variables'][v]
        ax.plot(HRS, r['mae_seasonal_naive'], color=GREY, lw=2, ls=':')
        ax.plot(HRS, r['before']['mae'], color=ORANGE, lw=2, ls='--')
        ax.plot(HRS, r['after']['mae'], color=BLUE, lw=2)
        ax.set_ylim(0)
    panels(draw, 'fig07_new_weather_error', [('Served forecast (with live correction)', BLUE, '-'), ('Without live correction', ORANGE, '--'),
                                             ('Same hour yesterday', GREY, ':')], 'Mean absolute error')


def fig08_correction():
    fig, axes = plt.subplots(1, 3, figsize=(11, 2.8), layout='constrained', sharey=True, sharex=True)
    keys = list(INPUT)[::-1]
    for ax, v in zip(axes, ('temp', 'rh', 'wind')):
        ax.axvline(0, color=INK2, lw=1)
        for y, i in enumerate(keys):
            r = R[i]['variables'][v]
            c, (lo, hi) = 100 * r['mae_change'], (100 * x for x in r['mae_change_ci'])
            col = BLUE if i == 'live' else GREY
            ax.plot([lo, hi], [y, y], color=col, lw=2)
            ax.plot(c, y, 'o', color=col, ms=8)
            ax.text(c, y + .2, f'{c:+.1f}%', ha='center', fontsize=8.5,
                    bbox=dict(fc='white', ec='none', pad=1))
        ax.set_yticks(range(3), [INPUT[i] for i in keys])
        ax.set_ylim(-.5, 2.6)
        ax.set_title(NAME[v])
        ax.set_xlabel('Change in error (%), left is better')
        ax.grid(axis='y', visible=False)
    save(fig, 'fig08_live_correction_effect')


def fig09_new_coverage():
    def draw(ax, v):
        r = R['live']['variables'][v]
        ax.axhline(80, color=INK2, lw=1, ls='--')
        ax.plot(HRS, 100 * np.array(r['before']['coverage_80']), color=ORANGE, lw=2, ls='--')
        ax.plot(HRS, 100 * np.array(r['after']['coverage_80']), color=BLUE, lw=2)
        ax.set_ylim(50, 100)
    panels(draw, 'fig09_new_weather_coverage', [('Served forecast (with live correction)', BLUE, '-'), ('Without live correction', ORANGE, '--'),
                                                ('Target 80%', INK2, '--')], 'Observations inside the\n80% range (%)', share=True)


def fig10_trace():
    tr = R['live']['trace']
    t = [datetime.fromisoformat(x) for x in tr['time']]
    fig, axes = plt.subplots(3, 1, figsize=(11, 6.4), layout='constrained', sharex=True)
    for ax, v in zip(axes, ('temp', 'rh', 'wind')):
        q = np.array(tr[v]['after'])
        ax.fill_between(t, q[:, 0], q[:, 2], color=BLUE, alpha=.2, lw=0)
        ax.plot(t, q[:, 1], color=BLUE, lw=1.5)
        ax.plot(t, tr[v]['obs'], color=ORANGE, lw=1.2, ls='--')
        ax.set_title(f'{NAME[v]} ({UNIT[v]})')
    axes[-1].xaxis.set_major_locator(mdates.WeekdayLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%d %b'))
    fig.legend([plt.Line2D([], [], color=BLUE, lw=2), plt.Rectangle((0, 0), 1, 1, color=BLUE, alpha=.2, lw=0),
                plt.Line2D([], [], color=ORANGE, lw=2, ls='--')], ['Forecast made 24 h earlier', '80% range', 'What happened'],
               loc='outside lower center', ncols=3)
    save(fig, 'fig10_forecast_24h_ahead')


# ── tables ───────────────────────────────────────────────────────────────────
def pct(x):
    return '–' if x is None else f'{100 * x:.0f}%'


def tables():
    t, s = {}, M['split']
    nd = dict(temp=3, rh=3, rain=3, wind=3, pres=3)
    unit = lambda v: f'{NAME[v]} ({UNIT[v]})'
    t['table1_error_by_horizon'] = (f"Stored backtest on the test year (24 Oct 2025 to 24 Oct 2026, {s['n_test_origins']:,} forecasts). Coverage is the share inside the 80% range.",
        ['Variable', 'Hours ahead', 'Model', 'MAE', 'RMSE', 'MAE, persistence', 'MAE, same hour yesterday', 'Better than persistence',
         'Better than same hour yesterday', 'Coverage before', 'Coverage after'],
        [[unit(v), str(h), CNAME[next(CHOSEN[v][b] for b in BANDS if int(b.split('-')[0]) <= h <= int(b.split('-')[1]))],
          *(f'{r[k][h - 1]:.{nd[v]}f}' for k in ('mae', 'rmse', 'mae_persistence', 'mae_seasonal_naive')),
          pct(r['skill_vs_persistence'][h - 1]), pct(r['skill_vs_seasonal_naive'][h - 1]),
          pct(r['coverage_80_uncalibrated'][h - 1]), pct(r['coverage_80'][h - 1])]
         for v in VARS for r in [T['chosen'][v]] for h in (1, 6, 12, 24, 48)])
    t['table2_candidates'] = ('Mean pinball loss of every candidate on the test year (lower is better). * marks the model Trident uses, chosen on the six months before.',
        ['Variable', 'Hours ahead'] + [CNAME[c] for c in CANDS],
        [[unit(v), dash(b)] + [f"{BAND[v][b][c]['pinball']:.4f}{'*' if CHOSEN[v][b] == c else ''}" for c in CANDS] for v in VARS for b in BANDS])

    def ev(r):
        x = tri(r)
        fc = x['hits'] + x['fa']
        return [str(x['hits'] + x['misses']), str(fc), str(x['hits']), pct(x['hits'] / (x['hits'] + x['misses'])),
                pct(x['fa'] / fc) if fc else '–', f"{x['hits'] / max(1, x['hits'] + x['misses'] + x['fa']):.2f}"]
    cols = ['Happened', 'Forecast', 'Caught', 'Hit rate', 'False alarm ratio', 'CSI']
    t['table3_heavy_rain_model'] = ('Heavy rain, Trident model on the test year. 24-hour events come from 3 separate storms.',
        ['Event', 'When', 'Estimate'] + cols,
        [['Rain ≥ 7.6 mm in an hour', f'{dash(b)} h', q] + ev(EV['hourly'][b][q]) for b in BANDS for q in ('p50', 'p90')] +
        [['Rain ≥ 64.5 mm in 24 h', WINDOWS[k], q] + ev(EV['acc24'][k][q]) for k in WINDOWS for q in ('p50', 'p90')])
    rows = []
    for key, lab in (('agencies_test_year', 'Test year'), ('agencies_since_2024', '25 Jan 2024 to 21 Dec 2026')):
        for k in WINDOWS:
            for n, r in R[key][k]['scores'].items():
                rows.append([lab, str(R[key][k]['storms']), WINDOWS[k], n] + ev(r))
    t['table4_heavy_rain_agencies'] = ('Rain ≥ 64.5 mm in 24 h, forecasts of the weather agencies (archived, issued before the forecast time) and the rule Trident builds on them.',
        ['Period', 'Storms', 'When', 'Source'] + cols, rows)
    rows = []
    for i in INPUT:
        for v in VARS:
            r = R[i]['variables'][v]
            m = lambda k, a: np.mean(r[a][k])
            fixed = v in ('rain', 'pres')
            lo, hi = r['mae_change_ci']
            rows.append([INPUT[i], unit(v), f"{m('mae', 'before'):.3f}", f"{m('mae', 'after'):.3f}",
                         'not corrected' if fixed else f"{r['mae_change']:+.1%} ({lo:+.1%} to {hi:+.1%})",
                         f"{np.mean(r['mae_seasonal_naive']):.3f}", f"{m('pinball', 'before'):.4f}", f"{m('pinball', 'after'):.4f}",
                         pct(m('coverage_80', 'before')), pct(m('coverage_80', 'after'))])
    L = R['live']
    t['table5_new_weather'] = (f"Weather after the training data (from 25 Oct 2026, {L['origins']} forecasts for the real input, {R['era5']['origins']} for ERA5), mean over 1–48 h, without and with the live correction. 95% CI from resampled 5-day blocks.",
        ['Input', 'Variable', 'MAE without', 'MAE with', 'Change (95% CI)', 'MAE, same hour yesterday', 'Pinball without', 'Pinball with',
         'Coverage without', 'Coverage with'], rows)
    d = lambda x: x[:10]
    t['table6_setup'] = ('Data and split.', ['Item', 'Value'],
        [['Place', 'Chennai (13.0827, 80.2707)'], ['Hourly rows', f"{s['rows']:,}"], ['Training', f"{d(s['train'][0])} to {d(s['train'][1])}"],
         ['Calibration and model choice', f"{d(s['calibration'][0])} to {d(s['calibration'][1])}, {s['n_cal_origins']:,} forecasts"],
         ['Test year', f"{d(s['test'][0])} to {d(s['test'][1])}, {s['n_test_origins']:,} forecasts"],
         ['Final models', 'Refitted on all data up to 2026-10-24'],
         ['New weather', f"{d(L['first_origin'])} to {d(L['last_origin'])}, {L['origins']} forecasts, every 3 h"],
         ['Models', '78 LightGBM quantile models and one GRU (64 units, last 72 h)'], ['Training time', f"{M['timing']['total_s'] / 60:.0f} min on a CPU"]])
    (OUT / 'tables').mkdir(exist_ok=True)
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Pt
    doc = Document()
    sec = doc.sections[0]
    sec.orientation, sec.page_width, sec.page_height = WD_ORIENT.LANDSCAPE, sec.page_height, sec.page_width
    tex = ['% Needs \\usepackage{booktabs}']
    esc = lambda x: (x.replace('%', '\\%').replace('≥', '$\\geq$').replace('–', '--').replace('°', '$^\\circ$').replace('’', "'"))
    for name, (cap, cs, rs) in t.items():
        with open(OUT / 'tables' / f'{name}.csv', 'w', newline='', encoding='utf-8-sig') as f:
            csv.writer(f).writerows([cs] + rs)
        tex += ['', '\\begin{table*}[t]\\centering\\footnotesize', f'\\caption{{{esc(cap)}}}\\label{{tab:weather_{name}}}',
                f"\\begin{{tabular}}{{{'l' * len(cs)}}}", '\\toprule', ' & '.join(map(esc, cs)) + ' \\\\', '\\midrule',
                *[' & '.join(map(esc, r)) + ' \\\\' for r in rs], '\\bottomrule', '\\end{tabular}', '\\end{table*}']
        doc.add_paragraph(f'Table {name[5]}. {cap}').runs[0].bold = True
        tb = doc.add_table(rows=0, cols=len(cs), style='Light Grid Accent 1')
        for r in [cs] + rs:
            for cell, v in zip(tb.add_row().cells, r):
                cell.paragraphs[0].add_run(v).font.size = Pt(8)
        doc.add_paragraph()
    with open(OUT / 'tables' / 'all_horizons.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['period', 'variable', 'hours_ahead', 'mae', 'rmse', 'pinball', 'bias', 'coverage_80', 'mae_same_hour_yesterday'])
        for lab, get in (('test year', lambda v: (T['chosen'][v], T['chosen'][v])),
                         ('from 25 Oct 2026, served', lambda v: (R['live']['variables'][v]['after'], R['live']['variables'][v]))):
            for v in VARS:
                a, b = get(v)
                w.writerows([lab, v, h] + [round(a[k][h - 1], 4) for k in ('mae', 'rmse', 'pinball', 'bias', 'coverage_80')] +
                            [round(b['mae_seasonal_naive'][h - 1], 4)] for h in HRS.tolist())
    (OUT / 'tables' / 'tables.tex').write_text('\n'.join(tex), encoding='utf-8')
    doc.save(OUT / 'tables' / 'tables.docx')


if __name__ == '__main__':
    verify()
    for name, fn in list(globals().items()):
        if name.startswith('fig') and callable(fn):
            fn()
            print('ok', name)
    tables()
