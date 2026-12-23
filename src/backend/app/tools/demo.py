"""Runs every demo scenario against the platform and reports pass or fail.

    python -m src.backend.app.tools.demo                      # everything, on a throwaway server
    python -m src.backend.app.tools.demo --list
    python -m src.backend.app.tools.demo cardiac_arrest no_teams --speed 1
    python -m src.backend.app.tools.demo --api http://localhost:8000 fall_still     # on a running server

Without --api it starts its own server on a free port with its own empty database, breaks it where a scenario calls
for that (kill, locked database, no internet, no models) and deletes it at the end: the real database is never
touched. With --api the demo requests are cancelled at the end but stay in that server's history.

The scenarios are in src/backend/app/demo/scenarios.py. Body signals are real recordings, or recordings with injected
signals where no recording of that emergency exists; each line says which. A pass means that the platform reacted as
designed, not that it is medically accurate.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional

import httpx

from ..config import PROJECT_ROOT
from ..demo.lab import Lab
from ..demo.scenarios import GROUPS, SCENARIOS, Run, Scenario, execute

PARALLEL = 6                    # wearers side by side; each is independent of the others


class Server:
    """A throwaway copy of the platform."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix='trident-demo-'))
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]
        self.url = f'http://127.0.0.1:{self.port}'
        self.extra: dict = {}
        self.proc: Optional[subprocess.Popen] = None

    def start(self) -> None:
        env = {**os.environ, 'TRIDENT_ENV': 'development', 'TRIDENT_DATABASE_URL': f"sqlite:///{(self.dir / 'demo.db').as_posix()}",
               'TRIDENT_JWT_SECRET': 'throwaway-demo-server-' + self.dir.name * 2, 'TRIDENT_SOS_RATE_PER_MIN': '100000',
               'TRIDENT_LOGIN_RATE_PER_MIN': '100000', 'TRIDENT_SEED_DEMO_USERS': 'true', 'TRIDENT_RUN_SCHEDULER': 'true', **self.extra}
        with open(self.dir / 'server.log', 'ab') as log:
            self.proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'src.backend.app.main:app', '--host', '127.0.0.1',
                                          '--port', str(self.port)], cwd=PROJECT_ROOT, env=env, stdout=log, stderr=log)
        end = time.time() + 60
        while time.time() < end:
            with contextlib.suppress(httpx.HTTPError):
                r = httpx.get(self.url + '/readyz', timeout=5, trust_env=False).json()['checks']
                if self.extra.get('TRIDENT_ML_ENABLED') == 'false' or r['wearable_ml']['ok']:
                    return
            if self.proc.poll() is not None:
                break
            time.sleep(0.3)
        raise SystemExit('The throwaway server did not start:\n' + (self.dir / 'server.log').read_text(errors='replace')[-2000:])

    def kill(self) -> None:
        if self.proc is not None:
            self.proc.kill()                              # no clean shutdown: that is the point
            self.proc.wait()

    def restart(self, **extra) -> None:
        self.kill()
        self.extra = extra
        self.start()

    @contextlib.contextmanager
    def locked_database(self):
        c = sqlite3.connect(self.dir / 'demo.db', isolation_level=None, timeout=10)
        c.execute('BEGIN IMMEDIATE')
        try:
            yield
        finally:
            c.rollback()
            c.close()

    def close(self) -> None:
        self.kill()
        for _ in range(40):                               # Windows frees the files a moment after the process ends
            shutil.rmtree(self.dir, ignore_errors=True)
            if not self.dir.exists():
                return
            time.sleep(0.25)
        print(f'Could not delete {self.dir}; you can remove it by hand')


def login(api: str, user: str, password: str) -> str:
    r = httpx.post(f'{api}/api/v1/auth/login', json={'username': user, 'password': password}, timeout=20, trust_env=False)
    if r.status_code != 200:
        raise SystemExit(f'Could not sign in as {user}: HTTP {r.status_code}')
    return r.json()['access_token']


def show(r: Run, verbose: bool) -> None:
    mark = {'passed': 'PASS', 'failed': 'FAIL', 'skipped': 'SKIP'}[r.status]
    src = '' if r.scenario.source == 'none' else f' [{r.scenario.source} signals]'
    print(f'{mark}  {r.scenario.id:16s} {r.scenario.title}{src}  {r.ended - r.started:.0f} s', flush=True)
    for x in r.lines if verbose or r.status != 'passed' else []:
        print(f"        {x['t']:6.1f}s {'ok ' if x['ok'] else '-- ' if x['ok'] is None else 'NOT'} {x['text']}", flush=True)


def report(runs: List[Run], speed: int) -> str:
    done = [r for r in runs if r.status != 'skipped']
    out = [f'# Demo scenarios, run of {time.strftime("%Y-%m-%d %H:%M")}', '',
           f"{sum(r.status == 'passed' for r in done)} of {len(done)} passed"
           + (f', {len(runs) - len(done)} skipped' if len(done) < len(runs) else '') + f'. Bands ran at {speed}x.', '',
           'Written by `python -m src.backend.app.tools.demo --report`. A pass means the platform reacted as designed. It is not',
           'a measure of medical accuracy: "injected" scenarios replace signals of a real recording, because no recording of that',
           'emergency was available.', '']
    for g, title in GROUPS.items():
        rows = [r for r in runs if r.scenario.group == g]
        if rows:
            out += [f'## {title}', '', '| Scenario | Signals | Expected | Result | What was seen |', '|---|---|---|---|---|']
            for r in rows:
                seen = '; '.join(x['text'] for x in r.lines if x['ok'] is not None).replace('|', '/')
                out.append(f'| {r.scenario.title} | {r.scenario.source} | {r.scenario.expected} | {r.status} | {seen} |')
            out.append('')
    return '\n'.join(out)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('scenarios', nargs='*', help='scenario ids (default: all)')
    ap.add_argument('--list', action='store_true', help='list the scenarios and stop')
    ap.add_argument('--api', help='use this running server instead of a throwaway one')
    ap.add_argument('--user', default='admin')
    ap.add_argument('--password', default='trident-demo-2026')
    ap.add_argument('--speed', type=int, default=10, choices=(1, 4, 10), help="how fast the bands' own clock runs")
    ap.add_argument('--verbose', '-v', action='store_true', help='show every step, not only of failures')
    ap.add_argument('--report', type=Path, help='also write the results to this .md file (and .json next to it)')
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError):
            stream.reconfigure(encoding='utf-8', errors='replace')
    if args.list:
        for g, title in GROUPS.items():
            print(f'\n{title}')
            for s in SCENARIOS.values():
                if s.group == g:
                    print(f'  {s.id:16s} {s.title}: {s.expected}')
        return 0
    unknown = [x for x in args.scenarios if x not in SCENARIOS]
    if unknown:
        ap.error(f"unknown scenario: {', '.join(unknown)} (see --list)")
    chosen = [SCENARIOS[x] for x in args.scenarios] or list(SCENARIOS.values())
    server = None if args.api else Server()
    api = (args.api or server.url).rstrip('/')
    runs: List[Run] = []
    started = time.time()
    try:
        if server:
            print('Starting a throwaway server ...', flush=True)
            server.start()
        relogin = lambda: login(api, args.user, args.password)
        token = relogin()

        def go(s: Scenario) -> None:
            if s.lane == 'server' and server is None:
                r = Run(s, None)
                r.status, r.ended = 'skipped', time.time()
                r.say('needs its own server: run without --api')
            else:
                lab = Lab(api, token, relogin)
                r = execute(s, lab, args.speed, server)
                with contextlib.suppress(Exception):
                    lab.stop()
            runs.append(r)
            show(r, args.verbose)

        lane = lambda name: [s for s in chosen if s.lane == name]
        with ThreadPoolExecutor(PARALLEL) as pool, ThreadPoolExecutor(1) as desk:
            jobs = [desk.submit(go, s) for s in lane('desk')] + [pool.submit(go, s) for s in lane('health')]
            for j in jobs:
                j.result()
        for s in lane('server'):
            go(s)
    finally:
        if server:
            server.close()
    failed = [r for r in runs if r.status == 'failed']
    print(f"\n{sum(r.status == 'passed' for r in runs)} passed, {len(failed)} failed, "
          f"{sum(r.status == 'skipped' for r in runs)} skipped in {time.time() - started:.0f} s")
    if args.report:
        order = list(SCENARIOS)
        runs.sort(key=lambda r: order.index(r.scenario.id))
        args.report.write_text(report(runs, args.speed), encoding='utf-8')
        args.report.with_suffix('.json').write_text(json.dumps(
            [{'id': r.scenario.id, 'status': r.status, 'source': r.scenario.source, 'seconds': round(r.ended - r.started, 1),
              'steps': r.lines} for r in runs], indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'Report: {args.report}')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
