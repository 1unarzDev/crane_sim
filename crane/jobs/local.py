"""The local runner: a study's jobs on this computer, in a detached process that outlives `crane jobs submit`.

    runners.yaml:  runners: {here: {type: local, parallel: 1, python: .venv/bin/python}}

Each job is `python -m crane_backends.batch --job JSON` (every core; `parallel` jobs at once through crane.study.exec's
pool, default 1) in OUT/<study>/jobs/local/<id>/, which holds what crane-batch leaves (progress.json, cell.json,
metrics.json, failure.json, artifacts/rows/) plus state.json ({status, exit, pid}). src/<repo> there links each
pinned repo's checkout (its url), so the job runs that checkout as it is. driver.pid names the detached process.

The same driver runs on another machine for the ssh runner (crane/jobs/ssh.py):

    python -m crane.jobs.local submit PLAN         # Runner.submit there: queued states, the detached driver
    python -m crane.jobs.local run PLAN            # the driver: every job not yet ended, in order
    python -m crane.jobs.local status PLAN         # {id: view} as JSON
    python -m crane.jobs.local cancel PLAN ID...   # {cancelled, unchanged} as JSON
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from crane.jobs.runner import ENDED, RunnerError

STATE = 'state.json'
DRIVER = 'driver.pid'
CANCELLED = 143            # crane-batch's exit on SIGTERM


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _write(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}')
    tmp.write_text(json.dumps(doc) + '\n')
    os.replace(tmp, path)


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True


def jobs_root(plan):
    return Path(plan['path']).parent / 'local'


def _repos(plan, job):
    shipped = {r['name']: r for r in plan.get('repos') or []}
    return [shipped.get(r['name'], r) for r in job['repos']]


# ---- the driver (here, or on the ssh runner's machine) ---------------------------------------------------------------

def run_job(job, d, repos, python):
    """One job in d, unless it was cancelled before it started. Returns its final state."""
    d = Path(d)
    state = _read(d / STATE) or {}
    if state.get('status') in ENDED:
        return state
    src = d / 'src'
    src.mkdir(parents=True, exist_ok=True)
    for r in repos:
        link = src / r['name'].replace('/', '__')
        target = Path(r['url']).expanduser().resolve()
        if link.is_symlink() and Path(os.readlink(link)) != target:
            link.unlink()
        if not link.exists():
            link.symlink_to(target)
    crane_root = src / 'crane_ml'
    env = {k: v for k, v in os.environ.items() if k not in ('CRANE_OUT_ROOT', 'RC_WORK_DIR')}
    env.update(CRANE_JOB_ID=job['id'], PYTHONPATH=os.pathsep.join(filter(None, [str(crane_root.resolve()),
                                                                              env.get('PYTHONPATH')])))
    with open(d / 'driver.log', 'ab') as log:
        proc = subprocess.Popen([python, '-m', 'crane_backends.batch', '--job', job['argv'][-1], '--run-dir', str(d)],
                                cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT)
        _write(d / STATE, {'status': 'running', 'pid': proc.pid, 'started': time.time()})
        code = proc.wait()
    status = 'done' if code == 0 else 'cancelled' if code == CANCELLED else 'failed'
    state = {'status': status, 'exit': code, 'ended': time.time()}
    _write(d / STATE, state)
    return state


def drive(plan_path, parallel=1, python=None):
    """Every job of the plan that has not ended, `parallel` at a time."""
    from crane.study.exec import pooled
    plan = {**json.loads(Path(plan_path).read_text()), 'path': str(plan_path)}
    root = jobs_root(plan)
    _write(root / DRIVER, {'pid': os.getpid()})
    todo = [(job, str(root / job['id']), _repos(plan, job), python or sys.executable) for job in plan['jobs']
            if (_read(root / job['id'] / STATE) or {}).get('status') not in ENDED]
    for _ in pooled(run_job, todo, int(parallel)):
        pass


def views(plan):
    """{id: view} from each job's state.json and progress.json; a running job whose driver is gone has failed."""
    root = jobs_root(plan)
    driver = (_read(root / DRIVER) or {}).get('pid')
    out = {}
    for job in plan['jobs']:
        d = root / job['id']
        state = _read(d / STATE)
        if state is None:
            continue
        status = state.get('status') or 'unknown'
        fail = _read(d / 'failure.json') or {}
        prog = _read(d / 'progress.json') or {}
        tb = (fail.get('traceback') or '').strip().splitlines()
        error = ': '.join(filter(None, [fail.get('reason'), tb[-1] if tb else None]))
        if status == 'running' and not _alive(state.get('pid')):
            status, error = 'failed', 'the job ended without a result (its runner was stopped)'
        if status == 'queued' and driver and not _alive(driver):
            status, error = 'failed', 'the driver stopped before this job started; submit again'
        total = prog.get('total') or len(job['task'].get('seeds') or [])
        out[job['id']] = {'status': status, 'fraction': (float(prog.get('done') or 0) / total) if total else None,
                          'worker': state.get('host'), 'error': error or None, 'why': None,
                          'eta_s': prog.get('eta_s') if status == 'running' else None}
    return out


def cancel(plan, ids):
    root = jobs_root(plan)
    got = {'cancelled': [], 'unchanged': []}
    for jid in ids:
        d = root / jid
        state = _read(d / STATE) or {}
        if state.get('status') == 'queued':
            _write(d / STATE, {'status': 'cancelled', 'exit': None, 'ended': time.time()})
        elif state.get('status') == 'running' and _alive(state.get('pid')):
            os.kill(int(state['pid']), signal.SIGTERM)      # crane-batch stops its group and exits 143
        else:
            got['unchanged'].append(jid)
            continue
        got['cancelled'].append(jid)
    return got


def wait(status, plan, timeout, poll_s):
    """Polls status(plan) until every job has ended: 'done', 'failed' or 'timeout'."""
    end = time.monotonic() + float(timeout)
    while True:
        v = status(plan)
        states = [(v.get(j['id']) or {}).get('status', 'unknown') for j in plan['jobs']]
        if all(s in ENDED for s in states):
            return 'done' if all(s == 'done' for s in states) else 'failed'
        if time.monotonic() >= end:
            return 'timeout'
        time.sleep(max(0.05, min(float(poll_s), end - time.monotonic())))


def run_dir_artifacts(d, source):
    """A job's outputs from its run dir (Runner.artifacts' shape)."""
    d = Path(d)
    side = {n: (lambda p=d / n: p) for n in ('cell.json', 'progress.json', 'metrics.json', 'failure.json')
            if (d / n).is_file()}
    state = (_read(d / STATE) or {}).get('status')
    man = _read(d / 'artifacts' / 'rows' / 'manifest.json')
    if state == 'done' and man:
        rows = d / 'artifacts' / 'rows'
        return {'status': 'ready', 'source': source, 'manifest': man, 'open': lambda name: rows / name, 'side': side}
    if state in ('failed', 'cancelled'):
        return {'status': 'failed', 'source': source, 'side': side}
    return {'status': 'missing', 'source': source}


# ---- the runner ----------------------------------------------------------------------------------------------------

class Runner:
    """Options: parallel (jobs at once, default 1: each job takes every core), python (default this one),
    poll_s (wait's poll, default 2)."""

    def __init__(self, name='local', options=None):
        opts = dict(options or {})
        self.name = name
        self.parallel = int(opts.pop('parallel', 1))
        self.python = str(Path(opts.pop('python')).expanduser()) if opts.get('python') else sys.executable
        self.poll_s = float(opts.pop('poll_s', 2.0))
        if opts:
            raise RunnerError(f'runner {name}: unknown option {sorted(opts)[0]!r} (parallel, python, poll_s)')

    def ship(self, repos):
        for r in repos:
            if not Path(r['url']).expanduser().is_dir():
                raise RunnerError(f'repo {r["name"]} is not a local checkout ({r["url"]})')
        return repos

    def submit(self, plan):
        root = jobs_root(plan)
        driver = (_read(root / DRIVER) or {}).get('pid')
        if driver and _alive(driver):
            raise RunnerError(f'{plan["study"]} is still running here (pid {driver})',
                              f'crane jobs wait {plan["study"]}, or crane jobs cancel {plan["study"]}')
        states = {}
        for job in plan['jobs']:
            d = root / job['id']
            if (_read(d / STATE) or {}).get('status') == 'done':
                states[job['id']] = 'exists'
                continue
            _write(d / STATE, {'status': 'queued'})
            states[job['id']] = 'created'
        root.mkdir(parents=True, exist_ok=True)
        with open(root / 'driver.log', 'ab') as log:
            proc = subprocess.Popen([self.python, '-m', 'crane.jobs.local', 'run', plan['path'], '--parallel',
                                     str(self.parallel)], stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True, env=_crane_env())
        _write(root / DRIVER, {'pid': proc.pid})
        return {'states': states}

    def wait(self, plan, timeout):
        return wait(self.status, plan, timeout, self.poll_s)

    def status(self, plan):
        return views(plan)

    def artifacts(self, plan, job):
        return run_dir_artifacts(jobs_root(plan) / job['id'], 'here')

    def cancel(self, plan, ids):
        return cancel(plan, ids)


def _crane_env():
    from crane import paths
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join(filter(None, [str(paths.ROOT), env.get('PYTHONPATH')]))
    return env


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='python -m crane.jobs.local', description='The local runner\'s driver.')
    ap.add_argument('verb', choices=('submit', 'run', 'status', 'cancel'))
    ap.add_argument('plan')
    ap.add_argument('ids', nargs='*')
    ap.add_argument('--parallel', type=int, default=1)
    a = ap.parse_args(argv)
    path = Path(a.plan).expanduser().resolve()
    if a.verb == 'run':
        drive(path, a.parallel)
        return 0
    plan = {**json.loads(path.read_text()), 'path': str(path)}
    if a.verb == 'submit':
        doc = Runner('local', {'parallel': a.parallel}).submit(plan)['states']
    else:
        doc = views(plan) if a.verb == 'status' else cancel(plan, a.ids)
    print(json.dumps(doc))
    return 0


if __name__ == '__main__':
    sys.exit(main())
