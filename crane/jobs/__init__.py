"""crane jobs: a study compiles to crane-job/1 jobs, a runner runs them, fetch brings the outputs back into the same
OUT/<study>/ layout a local run writes.

    jobs = compile.compile(study)                      # one job per (cell, seed chunk), about 15 min each
    crane jobs submit study.yaml --dry-run             # the plan; without --dry-run the runner gets it
    crane jobs wait boat01 --timeout 3600              # one bounded wait, then the status table
    crane jobs fetch boat01                            # OUT/boat01/<stage>/<arm>/<cell>/ rows + manifest.json

Which runner (local, ssh, or a plugin) comes from ~/.config/crane/runners.yaml or CRANE_RUNNER (crane/jobs/runner.py).
The names every piece shares (the study's output root, a cell's id and dir, a block's role, the plan file) are here.
"""

import json
import os
import re
from pathlib import Path

STUDIES_ROOT = Path.home() / '.cache' / 'crane' / 'studies'
PLAN = 'jobs/plan.json'          # under OUT/<study>/: what submit sent, read by status, wait, fetch, cancel and monitor
HELD_OUT = 'held-out'            # crane.study.guard.HELD_OUT: the guard owns the role vocabulary


def slug(text, n=40):
    return re.sub(r'[^A-Za-z0-9._-]+', '-', str(text)).strip('-.')[:n] or 'x'


def studies_root(root=None):
    """OUT: --out, else CRANE_STUDIES, else ~/.cache/crane/studies (never inside the repo)."""
    return Path(root or os.environ.get('CRANE_STUDIES') or STUDIES_ROOT).expanduser()


def study_name(study):
    name = getattr(study, 'name', None)
    if not name:
        cells = list(study.cells())
        name = cells[0].study if cells else None
    if not name:
        raise ValueError('the study has no name (set name: in the spec)')
    return str(name)


def cell_id(cell):
    """The id `crane study run-cell --cell` takes: the cell's own id, else stage.arm.<key digest>."""
    own = getattr(cell, 'id', None) or getattr(cell, 'cell_id', None)
    if own:
        return str(own)
    from crane.ids import digest
    return f'{slug(cell.stage or "main", 20)}.{slug(cell.arm, 30)}.{digest(cell.key)[:10]}'


def role_of(study, cell):
    """A cell's block role (dev, check, train, calib, held-out), or None when the study does not say."""
    role = getattr(cell, 'role', None)
    if role is None:
        blocks = getattr(study, 'blocks', None) or {}
        spec = blocks.get(cell.block) if isinstance(blocks, dict) else None
        role = spec.get('role') if isinstance(spec, dict) else getattr(spec, 'role', None)
    if role is None and cell.block and norm_role(cell.block) == HELD_OUT:
        role = HELD_OUT
    return norm_role(role) if role else None


def norm_role(role):
    from crane.study import guard
    return guard.norm_role(role)


def cell_dir(root, study, cell, name=None):
    """OUT/<study>/<stage>/<arm>/<cell id>: where a cell's rows and manifest.json live, local or fetched. A study
    that defines cell_dir(cell, root) decides instead."""
    own = getattr(study, 'cell_dir', None)
    if callable(own):
        return Path(own(cell, root))
    name = name or study_name(study)
    return studies_root(root) / name / slug(cell.stage or 'main') / slug(cell.arm) / slug(cell_id(cell), 120)


def plan_path(root, name):
    return studies_root(root) / name / PLAN


def load_plan(target, root=None):
    """(plan doc, path) for a study name, an OUT/<study> dir or a plan/jobs file; (None, path) when there is none."""
    p = Path(str(target)).expanduser()
    if p.is_file() and p.suffix == '.json':
        return plan_of(json.loads(p.read_text()), p), p
    if p.is_dir() and (p / PLAN).is_file():
        p = p / PLAN
    else:
        p = plan_path(root, target)
    return (plan_of(json.loads(p.read_text()), p) if p.is_file() else None), p


def plan_of(doc, path):
    """crane.jobs.plan/1 from a saved plan or a bare crane-job/1 list (or {jobs: [...]})."""
    if isinstance(doc, list):
        doc = {'jobs': doc}
    jobs = doc.get('jobs') or []
    first = jobs[0] if jobs else {}
    return {'schema': 'crane.jobs.plan/1', 'study': doc.get('study') or first.get('study'),
            'campaign': doc.get('campaign') or first.get('campaign'), **doc, 'jobs': jobs, 'path': str(path)}


def write_plan(root, name, jobs, extra=None):
    path = plan_path(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {'schema': 'crane.jobs.plan/1', 'study': name, 'campaign': jobs[0]['campaign'] if jobs else None,
           **(extra or {}), 'jobs': list(jobs)}
    from crane.progress import write_atomic
    write_atomic(path, json.dumps(doc, indent=1) + '\n')
    return plan_of(doc, path)
