"""crane jobs fetch STUDY: every finished job's rows into OUT/<study>/<stage>/<arm>/<cell>/, as a local run leaves
them, so `crane study report` reads both the same way.

    crane jobs fetch boat01                  # from the plan OUT/boat01/jobs/plan.json
    crane jobs fetch boat01 --json           # crane.jobs.fetch/1

The plan's runner says where a job's outputs are (Runner.artifacts: its rows manifest, a way to open each file, and
cell.json, progress.json, metrics.json, failure.json). They land in <cell>/parts/<job_id>/, each file checked against
the job's manifest.json sha256, and the cell's manifest.json lists every part's files (paths relative to the cell
dir). Fetching again skips what is in place.
"""

import hashlib
import json
import os
import shutil
from pathlib import Path

from crane import output
from crane.data.rows import MANIFEST, write_manifest
from crane.jobs import PLAN, load_plan, studies_root
from crane.jobs import runner as rn

SIDE = ('cell.json', 'progress.json', 'metrics.json', 'failure.json')


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _place(dest, man, opener):
    """Copies every manifest file into dest by opener(name) -> bytes/Path, checked by sha256. Returns rows placed."""
    dest.mkdir(parents=True, exist_ok=True)
    for f in man.get('files', []):
        target = dest / f['path']
        if target.is_file() and f.get('sha256') and _sha(target) == f['sha256']:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f'.{target.name}.part')
        _write(tmp, opener(f['path']))
        if f.get('sha256') and _sha(tmp) != f['sha256']:
            tmp.unlink()
            raise ValueError(f'{f["path"]}: sha256 differs from its manifest')
        os.replace(tmp, target)
    (dest / MANIFEST).write_text(json.dumps(man, indent=1, sort_keys=True) + '\n')
    return int(man.get('rows') or sum(int(f.get('rows') or 0) for f in man.get('files', [])))


def _write(target, src):
    if isinstance(src, Path):
        shutil.copyfile(src, target)
    else:
        target.write_bytes(src)


def fetch_job(plan, job, cell_root, runner):
    """One job into cell_root/parts/<job_id>/: (status, source, rows). status: fetched, present, missing, failed."""
    jid = job['id']
    dest = cell_root / 'parts' / jid
    have = _json(dest / MANIFEST)
    if have and have.get('files') and all((dest / f['path']).is_file() and f.get('sha256') and
                                          _sha(dest / f['path']) == f['sha256'] for f in have['files']):
        return 'present', 'here', int(have.get('rows') or sum(int(f.get('rows') or 0) for f in have['files']))
    got = runner.artifacts(plan, job) or {'status': 'missing', 'source': ''}
    status, source = got.get('status') or 'missing', got.get('source') or ''
    if status == 'ready':
        rows = _place(dest, got['manifest'], got['open'])
        status = 'fetched'
    else:
        rows = 0
    if status in ('fetched', 'failed'):
        dest.mkdir(parents=True, exist_ok=True)
        for name, opener in (got.get('side') or {}).items():
            try:
                if name in SIDE:
                    _write(dest / name, opener())
            except Exception:   # noqa: BLE001 - the rows are what matter; the side files are a convenience
                pass
    return status, source, rows


def merge_cell(cell_root):
    """cell_root/manifest.json over the cell's own files and every part's (paths relative to the cell dir)."""
    old = _json(cell_root / MANIFEST) or {}
    files = {f['path']: f for f in old.get('files', []) if (cell_root / f['path']).is_file()}
    columns = dict(old.get('columns') or {})
    jobs = set(old.get('jobs') or [])
    parts = cell_root / 'parts'
    for d in sorted(parts.iterdir()) if parts.is_dir() else []:
        man = _json(d / MANIFEST)
        if not man:
            continue
        jobs.add(d.name)
        columns.update(man.get('columns') or {})
        for f in man.get('files', []):
            rel = f'parts/{d.name}/{f["path"]}'
            files[rel] = {**f, 'path': rel}
    keep = {k: v for k, v in old.items() if k not in ('schema', 'columns', 'files', 'rows', 'jobs')}
    return write_manifest(cell_root, columns, sorted(files.values(), key=lambda f: f['path']),
                          {**keep, 'jobs': sorted(jobs)})


def fetch(plan, runner, root=None):
    """Every plan job: [{job, cell, status, source, rows}]; each touched cell's manifest merged."""
    name = plan['study']
    base = studies_root(root) / name
    out, cells = [], set()
    for job in plan['jobs']:
        spec = job.get('task') or {}
        cell_root = base / spec.get('cell_dir', f"{spec.get('stage') or 'main'}/{spec.get('arm')}/{spec.get('cell')}")
        try:
            status, source, rows = fetch_job(plan, job, cell_root, runner)
        except (ValueError, OSError) as error:
            status, source, rows = 'failed', f'{type(error).__name__}: {error}'[:160], 0
        except Exception as error:   # noqa: BLE001 - an unreachable runner: the job stays missing
            status, source, rows = 'missing', f'{runner.name}: {type(error).__name__}: {error}'[:160], 0
        if status == 'fetched':
            cells.add(cell_root)
        out.append({'job': job['id'], 'cell': spec.get('cell'), 'stage': spec.get('stage'), 'arm': spec.get('arm'),
                    'block': spec.get('block'), 'status': status, 'source': source, 'rows': rows,
                    'dir': str(cell_root)})
    for c in sorted(cells):
        merge_cell(c)
    return out


def main(args):
    out = args.output
    plan, path = load_plan(args.study, args.out)
    if plan is None:
        return out.usage('jobs fetch', f'no plan at {path}', f'crane jobs submit SPEC (writes {PLAN})')
    try:
        from crane.jobs.cli import runner_of
        runner = runner_of(plan, opts=rn.options(args.opt))
    except rn.RunnerError as error:
        return out.usage('jobs fetch', str(error), error.fix)
    rows = fetch(plan, runner, args.out)
    counts = {}
    for r in rows:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    doc = {'schema': 'crane.jobs.fetch/1', 'study': plan['study'], 'runner': runner.name,
           'out': str(studies_root(args.out) / plan['study']), 'counts': counts, 'jobs': rows}
    if out.doc(doc):
        return output.FAILED if counts.get('failed') else output.OK
    out.line(f"jobs fetch  {plan['study']}  from {runner.name}  -> {doc['out']}")
    shown = [r for r in rows if r['status'] != 'present']
    out.table([('status', 'job', 'stage/arm/block', 'rows', 'from')] +
              [(r['status'], r['job'], f"{r['stage'] or '-'}/{r['arm']}/{r['block'] or '-'}", str(r['rows']),
                r['source']) for r in shown[:40]])
    if len(shown) > 40:
        out.line(f'  ... {len(shown) - 40} more (--json has every one)')
    out.say('jobs fetch: ' + ', '.join(f'{k} {n}' for k, n in sorted(counts.items())))
    if counts.get('missing'):
        out.next(f"crane jobs status {plan['study']}", f"crane jobs fetch {plan['study']} (again once they end)")
    else:
        out.next(f"crane study report {plan.get('source') or plan['study']}")
    return output.FAILED if counts.get('failed') else output.OK
