"""crane jobs submit | wait | status | cancel: a study's jobs through the configured runner, digest style.

    crane jobs submit study.yaml --dry-run           # the plan table; nothing is sent
    crane jobs submit study.yaml --est-unit-s 12     # writes OUT/<study>/jobs/plan.json, then the runner submits
    crane jobs submit jobs.json --runner box         # a crane-job/1 list (or {jobs: [...]}) as is, to runner box
    crane jobs wait boat01 --timeout 3600            # one bounded wait, then the status table
    crane jobs status boat01                         # per stage/arm/block: done, running, queued, failed
    crane jobs cancel boat01                         # every job of the plan (or JOB... only)

The runner comes from --runner, else CRANE_RUNNER, else ~/.config/crane/runners.yaml, else local (crane/jobs/runner.py);
the plan records it, so wait, status, fetch and cancel go to the same one.
"""

import json
from pathlib import Path

from crane import output, progress
from crane.jobs import PLAN, load_plan, plan_of, write_plan
from crane.jobs import compile as cc
from crane.jobs import runner as rn

WAIT_EXIT = {'done': output.OK, 'failed': output.FAILED, 'timeout': output.TIMEOUT}


def runner_of(plan, name=None, opts=None):
    """The plan's runner (as submit recorded it), or `name` / the configured one for a plan that has none."""
    return rn.load(name or plan.get('runner'), {**(plan.get('options') or {}), **(opts or {})})


def _plan_rows(jobs):
    rows = [('stage', 'arm', 'block', 'role', 'kind', 'jobs', 'units', 'est/job', 'compute')]
    for r in cc.summarize(jobs):
        est = (progress.duration(r['est_min_s']) if r['est_min_s'] == r['est_max_s'] else
               f"{progress.duration(r['est_min_s'])}-{progress.duration(r['est_max_s'])}")
        rows.append((r['stage'] or '-', r['arm'], r['block'] or '-', r['role'] or '-', r['kind'], str(r['jobs']),
                     str(r['units']), est, f"{r['compute_s'] / 3600:.2f} h"))
    return rows


# ---- submit ---------------------------------------------------------------------------------------------------------

def compile_from(args):
    """(jobs, study name, warnings) from a study spec or a jobs file."""
    src = Path(args.source).expanduser()
    if not src.is_file():
        raise cc.CompileError(f'no file {src}')
    if src.suffix == '.json':
        plan = plan_of(json.loads(src.read_text()), src)
        if not plan['jobs'] or any(j.get('schema') != cc.SCHEMA for j in plan['jobs']):
            raise cc.CompileError(f'{src} holds no {cc.SCHEMA} jobs (crane study compile SPEC --write FILE makes '
                                  'them)')
        return plan['jobs'], plan['study'] or src.stem, []
    study, jobs = cc.compile_spec(
        src, stage=args.stage, block=args.block, est_unit_s=args.est_unit_s, est_from=args.est_from,
        measure_one=args.measure, skip_done=not args.no_skip_done, tags=list(args.tag or []), campaign=args.campaign,
        purpose=args.purpose, confirm=args.confirm, allow_dirty=args.allow_dirty, out_root=args.out, kind=args.kind)
    return jobs, cc.study_name(study), jobs.warnings


def submit_main(args):
    out = args.output
    try:
        jobs, name, warnings = compile_from(args)
    except (cc.CompileError, ValueError) as error:
        return out.usage('jobs submit', str(error))
    if not jobs and getattr(jobs, 'skip_reason', None):
        return out.usage('jobs submit', jobs.skip_reason, f'crane jobs submit {args.source} --confirm')
    if not jobs:
        out.say(f'jobs submit: nothing to run for {name} (every unit is done)')
        out.doc({'schema': 'crane.jobs.submit/1', 'study': name, 'jobs': [], 'submitted': False})
        return output.OK
    try:
        opts = rn.options(args.opt)
        runner = None if args.dry_run else rn.load(args.runner, opts)
    except rn.RunnerError as error:
        return out.usage('jobs submit', str(error), error.fix)
    label = runner.name if runner else args.runner or rn.selected()
    if out.json and args.dry_run:
        out.doc({'schema': 'crane.jobs.submit/1', 'study': name, 'runner': label, 'dry_run': True,
                 'warnings': warnings, 'plan': cc.summarize(jobs), 'jobs': jobs})
        return output.OK
    out.line(f'jobs submit  {name}  {len(jobs)} jobs  runner {label}  campaign {jobs[0]["campaign"]}')
    out.table(_plan_rows(jobs))
    for w in warnings:
        out.line(f'warning: {w}')
    if args.dry_run:
        out.say('jobs submit: dry run; nothing sent')
        out.next(f'crane jobs submit {args.source}' + (f' --est-unit-s {args.est_unit_s:g}' if args.est_unit_s
                                                        else ''))
        return output.OK
    repos = list({r['name']: r for j in jobs for r in j['repos']}.values())
    extra = {'runner': runner.name, 'options': opts, 'source': str(Path(args.source).expanduser().resolve())}
    try:
        plan = write_plan(args.out, name, jobs, {**extra, 'repos': runner.ship(repos)})
        got = runner.submit(plan)
    except rn.RunnerError as error:
        return out.fail('jobs submit', f'{runner.name}: {error}', error.fix)
    states = list((got.get('states') or {}).values())
    doc = {'schema': 'crane.jobs.submit/1', 'study': name, 'runner': runner.name, 'plan': plan['path'],
           'created': states.count('created'), 'exists': states.count('exists'),
           'duplicate': states.count('duplicate'), 'warnings': warnings}
    if out.doc(doc):
        return output.OK
    out.say(f'jobs submit: {doc["created"]} created, {doc["exists"]} already there, {doc["duplicate"]} equal to '
            f'running/done jobs; plan {plan["path"]}')
    out.next(f'crane jobs wait {name} --timeout 3600', f'crane monitor {name}')
    return output.OK


# ---- status ---------------------------------------------------------------------------------------------------------

def status_doc(plan, views):
    """Per (stage, arm, block): job counts by state and the failures, from the plan and {id: view}."""
    groups, fails = {}, []
    for j in plan['jobs']:
        s = j.get('task') or {}
        v = views.get(j['id']) or {}
        state = v.get('status') or 'unknown'
        g = groups.setdefault((s.get('stage'), s.get('arm'), s.get('block')), {
            'stage': s.get('stage'), 'arm': s.get('arm'), 'block': s.get('block'), 'role': s.get('role'),
            'jobs': 0, 'units': 0, 'states': {}})
        g['jobs'] += 1
        g['units'] += len(s.get('seeds') or [])
        g['states'][state] = g['states'].get(state, 0) + 1
        if state in ('failed', 'cancelled') or (state == 'queued' and v.get('why')):
            err = str(v.get('error') or v.get('why') or '').strip().splitlines()
            fails.append({'job': j['id'], 'state': state, 'error': err[-1][:240] if err else ''})
    rows = sorted(groups.values(), key=lambda g: tuple(str(g[k] or '') for k in ('stage', 'arm', 'block')))
    total = {}
    for g in rows:
        for k, n in g['states'].items():
            total[k] = total.get(k, 0) + n
    return {'schema': 'crane.jobs.status/1', 'study': plan.get('study'), 'runner': plan.get('runner'),
            'campaign': plan.get('campaign'), 'states': total, 'groups': rows, 'failures': fails,
            'finished': all(k in rn.ENDED for k in total)}


def render_status(doc, out):
    states = '  '.join(f'{k} {n}' for k, n in sorted(doc['states'].items()))
    out.line(f"jobs status  {doc['study']}  runner {doc['runner']}  campaign {doc['campaign']}  {states}")
    keys = sorted({k for g in doc['groups'] for k in g['states']})
    out.table([('stage', 'arm', 'block', 'jobs', 'units', *keys)] +
              [(g['stage'] or '-', g['arm'] or '-', g['block'] or '-', str(g['jobs']), str(g['units']),
                *(str(g['states'].get(k, 0)) for k in keys)) for g in doc['groups']])
    if doc['failures']:
        out.line('failures:')
        out.table([(f['state'], f['job'], f['error']) for f in doc['failures'][:10]])
        if len(doc['failures']) > 10:
            out.line(f"  ... {len(doc['failures']) - 10} more (--json has every one)")


def _status(args, plan, runner):
    out = args.output
    try:
        views = runner.status(plan)
    except Exception as error:   # noqa: BLE001 - unreachable, no token, a plugin bug: one line
        return None, out.fail('jobs status', f'cannot read {runner.name} ({str(error)[:160]})',
                              f'crane jobs status {plan["study"]} once {runner.name} answers')
    doc = status_doc(plan, views)
    if not out.doc(doc):
        render_status(doc, out)
    return doc, None


def _plan_and_runner(args, what):
    out = args.output
    plan, path = load_plan(args.study, args.out)
    if plan is None:
        return None, None, out.usage(f'jobs {what}', f'no plan at {path}', f'crane jobs submit SPEC (writes {PLAN})')
    try:
        return plan, runner_of(plan), None
    except rn.RunnerError as error:
        return None, None, out.usage(f'jobs {what}', str(error), error.fix)


def status_main(args):
    out = args.output
    plan, runner, code = _plan_and_runner(args, 'status')
    if code is not None:
        return code
    doc, code = _status(args, plan, runner)
    if code is not None:
        return code
    name = plan['study']
    if doc['failures']:
        out.next(f'crane monitor {name}')
    elif doc['finished']:
        out.next(f'crane jobs fetch {name}')
    else:
        out.next(f'crane jobs wait {name} --timeout 3600')
    return output.OK


# ---- wait -----------------------------------------------------------------------------------------------------------

def wait_main(args):
    out = args.output
    plan, runner, code = _plan_and_runner(args, 'wait')
    if code is not None:
        return code
    timeout = float(args.timeout)
    print(f'jobs wait: {len(plan["jobs"])} jobs of {plan["study"]} on {runner.name}, up to '
          f'{progress.duration(timeout)}', file=out.stderr, flush=True)
    try:
        ended = runner.wait(plan, timeout)
    except rn.RunnerError as error:
        return out.fail('jobs wait', f'{runner.name}: {error}', error.fix)
    code = WAIT_EXIT.get(ended, output.FAILED)
    doc, failed = _status(args, plan, runner)
    if failed is not None and code == output.OK:
        code = failed
    if code == output.TIMEOUT:
        out.fail('jobs wait', f'not every job ended in {progress.duration(timeout)} (jobs untouched)',
                 f'crane jobs wait {plan["study"]} --timeout 3600', output.TIMEOUT)
    elif ended == 'failed':
        out.fail('jobs wait', 'some jobs failed or were cancelled', f'crane monitor {plan["study"]}')
    if code == output.OK:
        out.next(f'crane jobs fetch {plan["study"]}')
    return code


# ---- cancel ---------------------------------------------------------------------------------------------------------

def cancel_main(args):
    out = args.output
    plan, runner, code = _plan_and_runner(args, 'cancel')
    if code is not None:
        return code
    known = [j['id'] for j in plan['jobs']]
    ids = list(args.jobs or known)
    unknown = sorted(set(ids) - set(known))
    if unknown:
        return out.usage('jobs cancel', f'{unknown[0]} is not a job of {plan["study"]}',
                         f'crane jobs status {plan["study"]} --json lists them')
    try:
        got = runner.cancel(plan, ids)
    except rn.RunnerError as error:
        return out.fail('jobs cancel', f'{runner.name}: {error}', error.fix)
    doc = {'schema': 'crane.jobs.cancel/1', 'study': plan['study'], 'runner': runner.name,
           'cancelled': list(got.get('cancelled') or []), 'unchanged': list(got.get('unchanged') or [])}
    if out.doc(doc):
        return output.OK
    out.say(f"jobs cancel: {len(doc['cancelled'])} cancelled, {len(doc['unchanged'])} unchanged (not queued or "
            'running)')
    out.next(f'crane jobs status {plan["study"]}')
    return output.OK
