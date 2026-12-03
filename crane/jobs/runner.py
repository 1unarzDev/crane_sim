"""Runners: what takes a study's crane-job/1 jobs somewhere, runs them and brings their outputs back.

    from crane.jobs import runner
    r = runner.load()             # CRANE_RUNNER, else runners.yaml's `runner:`, else local
    r = runner.load('box')        # one named in runners.yaml

~/.config/crane/runners.yaml (CRANE_RUNNERS moves it); nothing is configured by default, and then jobs run here:

    runner: box                   # the default runner
    grants: lab                   # optional: the runner whose grant hook bin/heavy asks before a unity/sim job
    runners:
      box: {type: ssh, host: box, python: .venv/bin/python}
      lab: {type: some_pkg.runner:Runner, path: ~/some_pkg, any: option}

``type`` is a built-in (local, ssh), an entry point in the ``crane.runners`` group, or ``module:Class`` (``path``,
a dir or a list, is added to sys.path); it defaults to the runner's name. Every other key is the runner's option.
A runner class is built as ``Class(name, options)`` and has the methods of ``Runner`` below.

A crane-job/1 job (crane/jobs/compile.py writes it): id, study, campaign, purpose, expect, order (the chunk's index in
its cell), kind (cpu | gpu), argv (``python3 -m crane_backends.batch --job JSON``), repos ([{name, url, ref}], url a
local path), needs ({os, tags, hosts, gpu, vram_gb, min_cpu, min_ram_gb, cuda}), est_seconds, inputs (local files
the job reads), and task (the JSON in argv: study, stage, arm, block, role, cell, cell_dir, seeds, spec_file, ...).
"""

import os
import sys
from pathlib import Path

ENTRY_POINTS = 'crane.runners'
BUILTIN = {'local': 'crane.jobs.local:Runner', 'ssh': 'crane.jobs.ssh:Runner'}
DEFAULT = 'local'
STATES = ('queued', 'running', 'done', 'failed', 'cancelled', 'unknown')
ENDED = ('done', 'failed', 'cancelled')


class RunnerError(RuntimeError):
    """A runner cannot do what was asked; the message names the cause and `fix` the next command."""

    def __init__(self, cause, fix=None):
        super().__init__(cause)
        self.fix = fix


class Runner:
    """The protocol (a runner need not subclass it). `plan` is the saved crane.jobs.plan/1: study, campaign, runner,
    options, source, repos (as ship returned them), path (the plan file) and jobs. Methods raise RunnerError."""
    name: str

    def ship(self, repos):
        """Make the pinned repos ([{name, url, ref}]) reachable where the jobs run; returns the repos to record."""
        raise NotImplementedError

    def submit(self, plan):
        """Send plan['jobs']; returns {states: {id: created|exists|duplicate}}."""
        raise NotImplementedError

    def wait(self, plan, timeout):
        """Block until every job has ended or timeout s pass: 'done', 'failed' (some failed or were cancelled) or
        'timeout' (jobs untouched)."""
        raise NotImplementedError

    def status(self, plan):
        """{id: view}: view = {status (one of STATES), fraction, worker, error, why, eta_s}; ids it does not know
        are left out."""
        raise NotImplementedError

    def artifacts(self, plan, job):
        """One job's outputs: {status: ready|failed|missing, source, manifest (crane.data.manifest/1, when ready),
        open(name) -> bytes or Path (a manifest file), side {name: () -> bytes or Path} (cell.json, progress.json,
        metrics.json, failure.json)}."""
        raise NotImplementedError

    def cancel(self, plan, ids):
        """Stop these jobs: {cancelled: [id], unchanged: [id]}."""
        raise NotImplementedError

    # Optional: progress(plan) -> {id: view} for crane monitor (default status); grant(kind, info, run, avail,
    # state_dir, log) -> exit or None and grant_line(state_dir) -> str for bin/heavy (see bin/heavy).


def config_path():
    return Path(os.environ.get('CRANE_RUNNERS') or Path.home() / '.config' / 'crane' / 'runners.yaml').expanduser()


def config():
    """runners.yaml as a dict ({} when there is none)."""
    path = config_path()
    if not path.is_file():
        return {}
    from crane import miniyaml
    try:
        doc = miniyaml.safe_load(path.read_text()) or {}
    except ValueError as error:
        raise RunnerError(f'{path}: {error}', f'fix the YAML in {path}') from None
    if not isinstance(doc, dict):
        raise RunnerError(f'{path} is not a mapping', f'see crane/jobs/runner.py for its keys')
    return doc


def selected(cfg=None):
    """The runner's name: CRANE_RUNNER, else runners.yaml's `runner:`, else local."""
    cfg = config() if cfg is None else cfg
    return os.environ.get('CRANE_RUNNER') or cfg.get('runner') or DEFAULT


def _class(target, path=None):
    import importlib
    for p in [path] if isinstance(path, str) else list(path or []):
        p = str(Path(p).expanduser())
        if p not in sys.path:
            sys.path.append(p)          # after crane's own: a plugin checkout's tests/ or yaml.py never shadows
    target = BUILTIN.get(target, target)
    if ':' not in target:
        from importlib.metadata import entry_points
        eps = entry_points()
        group = eps.select(group=ENTRY_POINTS) if hasattr(eps, 'select') else eps.get(ENTRY_POINTS, [])
        found = {ep.name: ep for ep in group}.get(target)
        if found is None:
            raise RunnerError(f'no runner type {target!r} (built-in: {", ".join(BUILTIN)}; none installed under '
                              f'{ENTRY_POINTS} by that name)', f'set type: in {config_path()}')
        return found.load()
    module, _, attr = target.partition(':')
    try:
        return getattr(importlib.import_module(module), attr)
    except (ImportError, AttributeError) as error:
        raise RunnerError(f'cannot load runner {target}: {error}',
                          f'check type: and path: in {config_path()}') from None


def load(name=None, options=None, cfg=None):
    """The runner called `name` (default selected()), built from its runners.yaml entry plus `options`."""
    cfg = config() if cfg is None else cfg
    name = name or selected(cfg)
    opts = dict((cfg.get('runners') or {}).get(name) or {})
    if name not in (cfg.get('runners') or {}) and name not in BUILTIN and ':' not in name:
        known = ', '.join(sorted({*BUILTIN, *(cfg.get('runners') or {})}))
        raise RunnerError(f'no runner {name!r} (known: {known})', f'add it under runners: in {config_path()}')
    opts.update(options or {})
    target, path = opts.pop('type', name), opts.pop('path', None)
    return _class(target, path)(name, opts)


def grant_runner():
    """The runner bin/heavy asks for grants (runners.yaml `grants:`), or None."""
    cfg = config()
    name = cfg.get('grants')
    return load(name, cfg=cfg) if name else None


def options(pairs):
    """KEY=VALUE strings (--opt) as a dict, values typed as YAML types them."""
    from crane import miniyaml
    out = {}
    for pair in pairs or ():
        key, sep, value = pair.partition('=')
        if not sep or not key:
            raise RunnerError(f'--opt {pair!r} is not KEY=VALUE', '--opt project=crane')
        out[key.strip()] = miniyaml.safe_load(value) if value.strip() else ''
    return out
