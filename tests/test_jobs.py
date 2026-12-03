"""crane jobs: study -> crane-job/1, the crane-batch runner, the local and ssh runners, monitor and fetch.

A tiny fake Study stands in for crane.study (w3-study owns it): Study.cells() -> Cell{study, stage, arm, axes,
condition, tier, seeds, block, key, role, id}, plus name, purpose, an optional held-out guard and optional jobs().
"""
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from crane import cli, output, progress
from crane.cache import UnitCache
from crane.jobs import compile as cc, fetch as cf
from crane.data.rows import RowWriter, read_rows, write_manifest
from crane import monitor
from crane_backends.batch import ClusterBackend

ROOT = Path(__file__).resolve().parents[1]
PINS = {'crane_ml': {'name': 'crane_ml', 'url': str(ROOT), 'ref': 'a' * 40},
        '_spec': {'repo': 'crane_ml', 'path': 'studies/s.yaml'}}


@dataclass
class Cell:
    study: str
    stage: str
    arm: str
    seeds: list
    block: str = 'dev'
    tier: str = 'T1'
    axes: dict = field(default_factory=dict)
    condition: dict = None
    est_unit_s: float = None
    role: str = None

    @property
    def key(self):
        return {'study': self.study, 'stage': self.stage, 'arm': self.arm, 'axes': self.axes, 'block': self.block}


class Study:
    def __init__(self, cells, blocks=None, jobs=None):
        self.name, self.purpose = 'toy01', 'Pairs two toy arms on shared seeds to test the job compiler end to end.'
        self._cells, self.blocks = cells, blocks or {'dev': {'role': 'dev'}, 'test': {'role': 'held-out'}}
        if jobs:
            self.jobs = jobs

    def cells(self):
        return iter(self._cells)


def _compile(study, **kw):
    return cc.compile(study, pins=dict(PINS), **kw)


def test_compile_sizes_jobs_pairs_arms_dedups_and_refuses_field_data_and_held_out(tmp_path):
    seeds = list(range(100))
    study = Study([Cell('toy01', 'A', arm, seeds) for arm in ('base', 'tuned')])
    jobs = _compile(study, est_unit_s=60.0)
    # 60 s units: 15 per job (15 min), 100 seeds -> 7 even chunks; every job inside 5-30 min, est honest
    assert len(jobs) == 14 and not jobs.warnings
    for j in jobs:
        n = len(j['task']['seeds'])
        assert j['est_seconds'] == pytest.approx(60.0 * n + cc.OVERHEAD_S)
        assert cc.JOB_MIN_S <= j['est_seconds'] <= cc.JOB_MAX_S
        assert j['schema'] == cc.SCHEMA and j['kind'] == 'cpu' and j['study'] == 'toy01'
        assert j['repos'] == [PINS['crane_ml']] and 'split' not in j['task']
        assert j['argv'][:-1] == cc.ARGV and json.loads(j['argv'][-1]) == j['task']
        assert j['task']['pass_seeds'] and j['task']['run_cell'] == j['task']['cell'] and not j['task']['confirm']
        assert j['purpose'] == Study([]).purpose and j['campaign'] == 'toy01'
    by_arm = {arm: [j['task']['seeds'] for j in jobs if j['task']['arm'] == arm] for arm in ('base', 'tuned')}
    assert by_arm['base'] == by_arm['tuned'] and sum(by_arm['base'], []) == seeds   # paired chunks, nothing lost
    assert [j['order'] for j in jobs if j['task']['arm'] == 'base'] == list(range(7))
    assert len({j['id'] for j in jobs}) == 14 and all(len(j['id']) <= 128 for j in jobs)

    # dedup: the same plan has the same ids; another commit, other ids; done units are left out
    assert [j['id'] for j in _compile(study, est_unit_s=60.0)] == [j['id'] for j in jobs]
    other = cc.compile(study, est_unit_s=60.0, pins={**PINS, 'crane_ml': {**PINS['crane_ml'], 'ref': 'b' * 40}})
    assert not {j['id'] for j in other} & {j['id'] for j in jobs}
    cache = UnitCache(tmp_path / 'units')
    base = study._cells[0]
    for s in range(30):
        cache.put(cc.unit_key(base, s, PINS['crane_ml']['ref']), {'success': 1})
    left = _compile(study, est_unit_s=60.0, done=cache)
    assert sorted(sum((j['task']['seeds'] for j in left if j['task']['arm'] == 'base'), [])) == seeds[30:]
    assert jobs[0]['task']['dedup'] != left[0]['task']['dedup']

    # sizing at the edges: a 40-min unit gets one seed per job (warned); a tiny cell is one job (warned)
    assert all(len(j['task']['seeds']) == 1 for j in _compile(Study([Cell('toy01', 'A', 'big', [1, 2])]),
                                                               est_unit_s=2400.0))
    small = _compile(Study([Cell('toy01', 'A', 'small', list(range(30)))]), est_unit_s=1.0)
    assert len(small) == 1 and 'under the 5 min' in small.warnings[0]
    with pytest.raises(cc.CompileError, match='no time estimate'):
        _compile(study)
    with pytest.raises(cc.CompileError, match='over the 240 min'):
        _compile(study, est_unit_s=cc.SEED_CAP_S + 1)

    # a study that packs its own jobs (crane.study's Study.jobs) decides chunks and run-cell ids; no --seeds then
    packed = Study([Cell('toy01', 'A', arm, [1, 2, 3, 4]) for arm in ('base', 'tuned')], jobs=lambda stage, block: [
        {'job_id': f'A.{arm}.x.j{k}', 'cell': cc.cell_id(Cell('toy01', 'A', arm, [1, 2, 3, 4])), 'seeds': seeds,
         'est_seconds': 400.0 * len(seeds)} for arm in ('base', 'tuned') for k, seeds in enumerate([[1, 2], [3, 4]])])
    pj = _compile(packed)
    assert [(j['task']['run_cell'], j['task']['seeds'], j['est_seconds']) for j in pj][:2] == [
        ('A.base.x.j0', [1, 2], 830.0), ('A.base.x.j1', [3, 4], 830.0)] and not any(j['task']['pass_seeds'] for j in pj)

    # field data never goes into jobs; look-alikes do
    for axes, cond in [({'log': '~/field_corpus_boat/2026-11/a.mcap'}, None),
                       ({}, {'source': '/home/x/data/lake_bags/run3'}),
                       ({'replay': '/tmp/session.db3'}, None), ({'replay': 'runs/x.mcap'}, None)]:
        bad = Study([Cell('toy01', 'A', 'replay', [1], axes=axes, condition=cond)])
        with pytest.raises(cc.CompileError, match='field data'):
            _compile(bad, est_unit_s=60.0)
    assert not cc.field_paths(['sandbags/x', 'docs/my.bag.md', 'bags', {'arm': 'bags'}])

    # held-out: left out without --confirm (jobs.skipped); with it only crane.study.guard may pass them, so a study it
    # cannot read fails closed
    cells = [Cell('toy01', 'A', 'base', [1, 2, 3], block='test', est_unit_s=200.0),
             Cell('toy01', 'A', 'base', [1, 2, 3], block='final', role='held-out', est_unit_s=200.0)]
    for c in cells:
        left = _compile(Study([c, Cell('toy01', 'A', 'base', [1, 2, 3], est_unit_s=200.0)]))
        assert left.skipped == [cc.cell_id(c)] and {j['task']['role'] for j in left} == {'dev'}
        assert '--confirm' in left.skip_reason and left.skip_reason in left.warnings
        with pytest.raises(cc.CompileError, match='nothing here can check its targets'):
            _compile(Study([c]), confirm=True)

    # pins: a dirty tracked file in the pinned repo is refused (the job would run the commit)
    repo = tmp_path / 'repo'
    repo.mkdir()
    git = lambda *a: subprocess.run(['git', '-C', str(repo), *a], check=True, capture_output=True)  # noqa: E731
    git('init', '-q')
    (repo / 'study.yaml').write_text('name: toy01\n')
    git('add', '.')
    git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'x')
    assert cc.pin_repo(repo, 'r')['ref'] == git('rev-parse', 'HEAD').stdout.decode().strip()
    (repo / 'study.yaml').write_text('name: changed\n')
    with pytest.raises(cc.CompileError, match='uncommitted'):
        cc.pin_repo(repo, 'r')
    (repo / 'lake_bags').mkdir()                                   # a tracked bag dir: a bundle would carry it
    (repo / 'lake_bags' / 'run1.db3').write_text('x')
    git('add', '.')
    git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'y')
    with pytest.raises(cc.CompileError, match='tracks field data'):
        cc.pin_repo(repo, 'r')


FAKE_RUN_CELL = textwrap.dedent('''
    import math, os, sys, time
    from crane.progress import Progress
    from crane.data.rows import RowWriter, write_manifest
    spec, cell, seeds, out = sys.argv[1:5]
    seeds = [int(s) for s in seeds.split(',')]
    if cell.endswith('crash'):
        raise RuntimeError('the plant diverged at t=3.2 s')
    if cell.endswith('stall'):
        time.sleep(60)
    if cell.endswith('slow'):                       # one long unit: nothing writes progress.json while it runs
        time.sleep(float(os.environ.get('SLOW_S', '1.5')))
    if cell.endswith('steps'):                      # many short units, a grandchild in the group, its pid on disk
        g = __import__('subprocess').Popen(['sleep', '300'])
        open(os.environ['PIDS'], 'w').write(f'{os.getpid()} {g.pid}')
        with Progress(None, total=len(seeds), every_s=0) as p:
            for s in seeds:
                time.sleep(0.3)
                p.step()
        sys.exit(0)
    schema = {'seed': 'int', 'arm': 'str', **{f'm{i}': 'float' for i in range(1200)}, 'bad': 'float'}
    w = RowWriter(out, schema, fmt='csv', part=0)
    with Progress(None, total=len(seeds), every_s=0) as p:
        for s in seeds:
            for ep in range(3):
                w.write({'seed': s, 'arm': 'base', **{f'm{i}': s + ep + i for i in range(1200)}, 'bad': math.nan})
            p.step()
    write_manifest(out, schema, w.close(), {})
''')


def _backend(tmp_path, cell, role='dev', stall_s=None, **options):
    script = tmp_path / 'fake_run_cell.py'
    script.write_text(FAKE_RUN_CELL)
    spec = {'schema': 'crane.cluster.job/1', 'study': 'toy01', 'stage': 'A', 'arm': 'base', 'block': 'dev',
            'role': role, 'cell': cell, 'cell_dir': f'A/base/{cell}', 'seeds': [4, 5, 6],
            'spec_file': {'text': 'name: toy01\n', 'name': 'study.yaml'}, 'stall_s': stall_s or 600}
    b = ClusterBackend('crane_batch', {'command': ['{python}', str(script), '{spec}', '{cell}', '{seeds}', '{out}'],
                                       'poll_s': 0.1, 'stall_s': stall_s, **options})
    work = tmp_path / f'work-{cell}'
    b.prepare(SimpleNamespace(job={'job_id': f'crane/toy01.A.base.c0.{cell}', 'spec': spec}, work_dir=work,
                              repos={'crane_ml': str(ROOT)}))
    return b


def test_batch_backend_runs_a_cell_and_keeps_the_compute_contract(tmp_path, monkeypatch):
    monkeypatch.delenv('CRANE_RUN_DIR', raising=False)
    monkeypatch.delenv('CRANE_OUT_ROOT', raising=False)
    b = _backend(tmp_path, 'A.base.ok')
    rd = b.run(0)
    state = progress.read(rd)
    assert state['phase'] == 'done' and state['done'] == state['total'] == 3
    m = json.loads((rd / 'metrics.json').read_text())
    assert len(m) <= 1000 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in m.values())
    assert m['rows'] == 9 and m['units'] == 3 and m['m0.mean'] == pytest.approx(6.0) and 'bad.mean' not in m
    assert b.metrics(rd) == pytest.approx({k: float(v) for k, v in m.items()})
    cell = json.loads((rd / 'cell.json').read_text())
    assert cell['role'] == 'dev' and cell['job_id'] == 'toy01.A.base.c0.A.base.ok' and cell['host']
    man = json.loads((rd / 'artifacts' / 'rows' / 'manifest.json').read_text())
    assert man['rows'] == 9 and man['cell'] == 'A.base.ok' and man['seeds'] == [4, 5, 6]
    names = {name for _, name, _ in b.artifacts(rd)}
    assert {'metrics.json', 'progress.json', 'cell.json', 'artifacts/rows/manifest.json'} <= names
    assert {f'artifacts/rows/{f["path"]}' for f in man['files']} <= names
    assert len(list(read_rows(rd / 'artifacts' / 'rows'))) == 9

    # with an output root (a rented box's /workspace/out) the rows go to OUT_ROOT/<study>/<job_id>/
    monkeypatch.setenv('CRANE_OUT_ROOT', str(tmp_path / 'box-out'))
    rd = _backend(tmp_path, 'A.base.ok2').run(0)
    box = tmp_path / 'box-out' / 'toy01' / 'toy01.A.base.c0.A.base.ok2'
    assert len(list(read_rows(box))) == 9 and (rd / 'artifacts/rows/manifest.json').is_file()
    assert [p.name for p in (rd / 'artifacts' / 'rows').iterdir()] == ['manifest.json']
    monkeypatch.delenv('CRANE_OUT_ROOT')

    # the feed publishes metric means, so only dev and check jobs have them: held-out (flagged touched) and a role-less
    # job report counts only
    counts = {'rows', 'failed', 'units', 'wall_s', 'units_per_s', 'touched_held_out'}
    for role in ('held-out', None):           # check blocks publish means, like dev
        rd = _backend(tmp_path, f'A.base.{role}', role=role).run(0)
        m = json.loads((rd / 'metrics.json').read_text())
        assert set(m) == counts and m['touched_held_out'] == (role == 'held-out')
    assert json.loads((rd.parents[2] / 'work-A.base.held-out/runs/s0/cell.json').read_text())['touched_held_out']
    man = json.loads((tmp_path / 'work-A.base.held-out/runs/s0/artifacts/rows/manifest.json').read_text())
    assert man['touched_held_out'] is True

    # a unit longer than the heartbeat: the runner keeps progress.json fresh while nothing else writes it
    b = _backend(tmp_path, 'A.base.slow', heartbeat_s=0.3)
    run = __import__('threading').Thread(target=lambda: b.run(0))
    pfile = tmp_path / 'work-A.base.slow' / 'runs' / 's0' / 'progress.json'
    run.start()
    writes = set()
    while run.is_alive():
        if pfile.is_file():
            writes.add(pfile.stat().st_mtime_ns)
        time.sleep(0.05)
    assert len(writes) >= 3                                   # a 1.5 s unit with a 0.3 s heartbeat rewrites it several times
    assert progress.read(pfile.parent)['phase'] == 'done'

    # failures leave their reason and a traceback sample
    with pytest.raises(RuntimeError, match='crashed.*plant diverged'):
        _backend(tmp_path, 'A.base.crash').run(0)
    fail = json.loads((tmp_path / 'work-A.base.crash' / 'runs' / 's0' / 'failure.json').read_text())
    assert fail['reason'] == 'crashed' and fail['traceback'].startswith('Traceback')
    assert progress.read(tmp_path / 'work-A.base.crash' / 'runs' / 's0')['phase'] == 'failed'
    with pytest.raises(RuntimeError, match='timed out without progress'):
        _backend(tmp_path, 'A.base.stall', stall_s=0.5).run(0)


def _cell(root, rel, meta, done, total, metrics=None, failure=None):
    d = root / rel
    d.mkdir(parents=True)
    p = progress.Progress(d, total=total, every_s=0, label=meta['cell'])
    p.step(done)
    (d / 'cell.json').write_text(json.dumps(meta))
    if metrics:
        (d / 'metrics.json').write_text(json.dumps(metrics))
    if failure:
        (d / 'failure.json').write_text(json.dumps(failure))
    return d


def test_monitor_merges_local_and_runner_views_and_shows_progress_only_on_held_out(tmp_path):
    study = tmp_path / 'toy01'
    base = {'study': 'toy01', 'stage': 'A', 'arm': 'base'}
    _cell(study, 'A/base/c1', {**base, 'block': 'dev', 'role': 'dev', 'cell': 'c1', 'job_id': 'j1', 'host': 'h1'},
          3, 10, {'rows': 30, 'success.mean': 0.5})
    _cell(study, 'A/base/c2', {**base, 'block': 'dev', 'role': 'dev', 'cell': 'c2', 'job_id': 'j2', 'host': 'h2'},
          5, 10, {'rows': 10, 'success.mean': 0.9},
          {'reason': 'timed out without progress', 'traceback': 'Traceback\nTimeoutError: stuck', 'host': 'h2'})
    _cell(study, 'A/base/h1', {**base, 'block': 'test', 'role': 'held-out', 'cell': 'h1', 'job_id': 'j3'},
          2, 8, {'rows': 20, 'success.mean': 0.777})
    # the runner also knows j1 (counted once: the local copy is fresher) and a queued j4
    plan = {'campaign': 'toy01', 'jobs': [
        {'id': 'j1', 'task': {**base, 'block': 'dev', 'role': 'dev', 'cell': 'c1', 'seeds': [1, 2]}},
        {'id': 'j4', 'task': {**base, 'block': 'dev', 'role': 'dev', 'cell': 'c3', 'seeds': [3, 4]}}]}
    views = {'j1': {'status': 'running', 'fraction': 0.5, 'worker': 'h1'}, 'j4': {'status': 'queued', 'eta_s': 600}}
    entries = monitor.local_entries(study) + monitor.runner_entries(plan, views)
    groups = {g['block']: g for g in monitor.merge(entries)}
    dev, held = groups['dev'], groups['test']
    assert (dev['done'], dev['total']) == (8, 22) and dev['jobs']['queued'] == 1 and dev['hosts'] == ['h1', 'h2']
    assert dev['metrics'] == {'success': pytest.approx((0.5 * 30 + 0.9 * 10) / 40)}
    assert dev['failures'][0]['reason'] == 'timed out without progress' and 'stuck' in dev['failures'][0]['traceback']
    assert (held['done'], held['total'], held['metrics']) == (2, 8, None)

    doc = monitor.snapshot(str(study), remote=False)
    assert doc['schema'] == 'crane.monitor/1' and len(doc['groups']) == 2 and not doc['finished']
    lines = []
    out = output.Output(stdout=SimpleNamespace(write=lambda s: lines.append(s), flush=lambda: None))
    monitor.render(doc, out)
    text = ''.join(lines)
    assert 'held-out: progress only' in text and '0.777' not in text and 'success 0.6' in text


def _part(d, job, rows, study='toy01'):
    schema = {'seed': 'int', 'success': 'float'}
    w = RowWriter(d, schema, fmt='csv', part=0)
    for s in rows:
        w.write({'seed': s, 'success': s / 10})
    return write_manifest(d, schema, w.close(), {'study': study, 'job_id': job})


class FakeRunner:
    """Runner.artifacts from a dict: {job id: (status, source, files {name: bytes or Path})}."""
    name = 'fake'

    def __init__(self, store):
        self.store = store

    def artifacts(self, plan, job):
        status, source, files = self.store.get(job['id'], ('missing', '', {}))
        man = json.loads(files['manifest.json']) if 'manifest.json' in files else None
        return {'status': status, 'source': source, 'manifest': man, 'open': lambda name: files[name],
                'side': {n: (lambda v=v: v) for n, v in files.items() if n in cf.SIDE}}


def test_fetch_puts_runner_outputs_in_the_local_layout_checked_and_once(tmp_path):
    out, staged = tmp_path / 'studies', tmp_path / 'staged'
    task = {'study': 'toy01', 'stage': 'A', 'arm': 'base', 'block': 'dev', 'cell': 'A.base.x',
            'cell_dir': 'A/base/A.base.x'}
    plan = {'study': 'toy01', 'jobs': [{'id': f'j{i}', 'campaign': 'toy01', 'task': {**task, 'seeds': seeds}}
                                       for i, seeds in enumerate([[1, 2], [3, 4], [5], [6]])]}
    _part(staged / 'j0', 'j0', [1, 2])
    _part(staged / 'j1', 'j1', [3, 4])
    rows_file = json.loads((staged / 'j1' / 'manifest.json').read_text())['files'][0]['path']
    runner = FakeRunner({
        'j0': ('ready', 'box7', {'manifest.json': (staged / 'j0' / 'manifest.json').read_bytes(),   # a file there
                                 rows_file: staged / 'j0' / rows_file}),
        'j1': ('ready', 'pool', {'manifest.json': (staged / 'j1' / 'manifest.json').read_bytes(),   # bytes
                                 rows_file: (staged / 'j1' / rows_file).read_bytes(), 'metrics.json': b'{"rows": 2}'}),
        'j2': ('ready', 'pool', {'manifest.json': (staged / 'j1' / 'manifest.json').read_bytes(),   # corrupt rows
                                 rows_file: b'seed,success\n9,9\n'})})
    rows = {r['job']: r for r in cf.fetch(plan, runner, out)}
    assert [rows[j]['status'] for j in ('j0', 'j1', 'j2', 'j3')] == ['fetched', 'fetched', 'failed', 'missing']
    assert rows['j0']['source'] == 'box7' and rows['j1']['source'] == 'pool' and 'sha256' in rows['j2']['source']
    cell = out / 'toy01' / 'A' / 'base' / 'A.base.x'
    man = json.loads((cell / 'manifest.json').read_text())
    assert man['schema'] == 'crane.data.manifest/1' and man['jobs'] == ['j0', 'j1'] and man['rows'] == 4
    assert sorted(int(r['seed']) for r in read_rows(cell)) == [1, 2, 3, 4]
    assert (cell / 'parts' / 'j1' / 'metrics.json').is_file() and not (cell / 'parts' / 'j2' / rows_file).exists()
    again = {r['job']: r['status'] for r in cf.fetch(plan, runner, out)}                  # idempotent
    assert again['j0'] == again['j1'] == 'present' and again['j3'] == 'missing'
    assert json.loads((cell / 'manifest.json').read_text()) == man


def _runner_proc(tmp_path, pids):
    script = tmp_path / 'fake_run_cell.py'
    script.write_text(FAKE_RUN_CELL)
    job = {'study': 'toy01', 'stage': 'A', 'arm': 'base', 'block': 'dev', 'role': 'dev', 'cell': 'A.base.steps',
           'seeds': list(range(200)), 'spec_file': {'text': 'name: toy01\n', 'name': 'study.yaml'}}
    cmd = json.dumps(['{python}', str(script), '{spec}', '{cell}', '{seeds}', '{out}'])
    env = {**os.environ, 'PIDS': str(pids), 'CRANE_BATCH_POLL_S': '0.1', 'PYTHONPATH': str(ROOT)}
    env.pop('CRANE_OUT_ROOT', None)
    p = subprocess.Popen([sys.executable, '-m', 'crane_backends.batch', '--job', json.dumps(job), '--run-dir',
                          str(tmp_path / 'run'), '--command', cmd, '--yield-s', '5'], cwd=ROOT, env=env)
    end = time.monotonic() + 30
    while not pids.is_file() or not pids.read_text().strip():
        assert time.monotonic() < end and p.poll() is None
        time.sleep(0.05)
    return p, [int(x) for x in pids.read_text().split()]


def _gone(pid, within=15.0):
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:                                         # a zombie still answers kill 0: reap it if it is ours
            if os.waitpid(pid, os.WNOHANG)[0]:
                return True
        except ChildProcessError:
            pass
        if Path(f'/proc/{pid}/stat').is_file() and ') Z' in Path(f'/proc/{pid}/stat').read_text():
            return True
        time.sleep(0.1)
    return False


def test_batch_runner_yields_on_sigusr1_and_never_leaves_the_child_running(tmp_path):
    # SIGUSR1: the current unit finishes, the whole group stops, exit 75 (a release)
    p, (child, grandchild) = _runner_proc(tmp_path / 'y', (tmp_path / 'y').mkdir() or tmp_path / 'y' / 'pids')
    time.sleep(0.5)
    p.send_signal(signal.SIGUSR1)
    assert p.wait(timeout=30) == 75
    assert _gone(child) and _gone(grandchild)
    assert progress.read(tmp_path / 'y' / 'run')['phase'] == 'yielded'

    # kill -9 of the runner (a lease lost, a worker killed): its watchdog stops the child's group
    p, (child, grandchild) = _runner_proc(tmp_path / 'k', (tmp_path / 'k').mkdir() or tmp_path / 'k' / 'pids')
    p.kill()
    p.wait(timeout=10)
    assert _gone(child) and _gone(grandchild)


def _git(where, *argv):
    return subprocess.run(['git', '-C', str(where), *argv], check=True, capture_output=True, text=True,
                          env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}).stdout.strip()


@pytest.mark.parametrize('kind', ['local', 'ssh'])
def test_a_runner_runs_a_real_study_end_to_end(kind, tmp_path, monkeypatch, capsys):
    """The Runner contract through the CLI: submit, wait, status, fetch and cancel on a real crane.study spec in its
    own repo. ssh goes through deploy's transport to a stand-in home (host local:DIR), shipping crane_ml's HEAD."""
    import crane.study as study_mod
    monkeypatch.delenv('CRANE_OUT_ROOT', raising=False)
    repo, out = tmp_path / 'study-repo', tmp_path / 'studies'
    repo.mkdir()
    (tmp_path / 'far').mkdir()                          # the ssh stand-in's home
    (repo / 'tasks.py').write_text(textwrap.dedent('''
        import random
        def noisy(args, seed, cell):
            return {'y': float(args.get('x', 0.0)) + random.Random(seed).gauss(0, 1)}
    '''))
    (repo / 'study.yaml').write_text(textwrap.dedent('''\
        name: tasks
        purpose: Pairs two toy task arms on shared seeds to check a runner end to end.
        arms:
          a: {task: tasks.py:noisy, args: {x: 0.0}}
          b: {task: tasks.py:noisy, args: {x: 0.5}}
        seeds: {dev: {role: dev, seeds: '0:4'}, test: {role: held-out, seeds: '50:53'}}
        targets: targets.yaml
        '''))
    _git(repo, 'init', '-q')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'study')
    spec = repo / 'study.yaml'
    study = study_mod.load(spec)
    names = {c.id for c in study.cells()}
    _, jobs = cc.compile_spec(spec, est_unit_s=60.0, allow_dirty=True, out=out / 'tasks')
    assert len(jobs.skipped) == 2 and {j['task']['role'] for j in jobs} == {'dev'}           # held-out: left out
    assert all(j['task']['run_cell'].split('.j')[0] in names for j in jobs)

    options = {'local': {'type': 'local', 'poll_s': 0.2},
               'ssh': {'type': 'ssh', 'host': f'local:{tmp_path / "far"}', 'python': sys.executable, 'poll_s': 0.2}}
    (tmp_path / 'runners.yaml').write_text(json.dumps({'runner': 'r', 'runners': {'r': options[kind]}}))
    monkeypatch.setenv('CRANE_RUNNERS', str(tmp_path / 'runners.yaml'))
    common = ['--out', str(out)]
    assert cli.main(['--json', 'jobs', 'submit', str(spec), '--est-unit-s', '60', '--allow-dirty', *common]) == 0
    sent = json.loads(capsys.readouterr().out)
    assert (sent['runner'], sent['created']) == ('r', len(jobs))
    assert cli.main(['--json', 'jobs', 'wait', 'tasks', '--timeout', '120', *common]) == 0, capsys.readouterr().err
    status = json.loads(capsys.readouterr().out)
    assert status['finished'] and status['states'] == {'done': len(jobs)}
    assert cli.main(['--json', 'jobs', 'fetch', 'tasks', *common]) == 0
    fetched = json.loads(capsys.readouterr().out)
    assert fetched['counts'] == {'fetched': len(jobs)}
    for job in jobs:
        cell = out / 'tasks' / job['task']['cell_dir']
        assert sorted(int(r['seed']) for r in read_rows(cell)) == job['task']['seeds']
        m = json.loads((cell / 'parts' / job['id'] / 'metrics.json').read_text())
        assert 'y.mean' in m and m['touched_held_out'] == 0
    assert cli.main(['--json', 'jobs', 'cancel', 'tasks', *common]) == 0                   # every job has ended
    assert json.loads(capsys.readouterr().out)['unchanged'] == [j['id'] for j in jobs]
    if kind == 'ssh':                                   # the commit, not this checkout, ran there
        head = _git(ROOT, 'rev-parse', 'HEAD')
        assert (tmp_path / 'far' / '.cache/crane/jobs/src' / f'crane_ml-{head[:12]}' / '.crane-ref').is_file()


def test_a_study_with_scenario_packs_carries_them_and_unpacks_them_by_name(tmp_path, monkeypatch):
    from crane import pack
    scenario = tmp_path / 'scenario-s0.json'
    scenario.write_text('{}')
    packed, manifest = pack.make({scenario.name: scenario}, {'domain': 'toy'}, tmp_path / 'toy-courses.tar.zst')
    study = Study([Cell('toy01', 'A', 'base', list(range(10)))])
    assert 'inputs' not in _compile(study, est_unit_s=60.0)[0]
    study.inputs = [str(packed)]
    job, = _compile(study, est_unit_s=60.0)
    assert job['inputs'] == [str(packed)] and job['task']['inputs'] == [str(packed)]
    study.inputs = [str(tmp_path / 'gone.tar.zst')]
    with pytest.raises(cc.CompileError, match='crane env pack'):
        _compile(study, est_unit_s=60.0)
    # on the box: the pack is found in $CRANE_INPUTS_DIR by name, verified, and its dir joins CRANE_SCENARIOS
    box = tmp_path / 'in'
    box.mkdir()
    shutil.copy(packed, box / packed.name)
    monkeypatch.setenv('CRANE_INPUTS_DIR', str(box))
    monkeypatch.delenv('CRANE_SCENARIOS', raising=False)
    dirs = pack.unpack_inputs(['/elsewhere/' + packed.name], tmp_path / 'out')
    assert os.environ['CRANE_SCENARIOS'] == dirs[0] and (Path(dirs[0]) / scenario.name).read_text() == '{}'
