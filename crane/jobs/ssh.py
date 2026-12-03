"""The ssh runner: a study's jobs on another machine, through deploy's ssh transport and the local runner's driver.

    runners.yaml:  runners: {box: {type: ssh, host: box, python: .venv/bin/python, parallel: 1}}

ship copies each pinned repo at its commit (`git archive`; crane_ml only the crane/runtime.sparse dirs) to
ROOT/src/<name>-<commit12>/ on the host, once. submit sends the plan to ROOT/<study>/jobs/plan.json and starts
`python -m crane.jobs.local submit` there from the shipped crane, so the jobs run exactly as the local runner runs
them, detached; status and cancel ask that driver, and fetch pulls a job's run dir back into
OUT/<study>/jobs/<runner>/<id>/ first. ROOT is relative to the host's home (default .cache/crane/jobs). The host needs
ssh keys (BatchMode), rsync and a Python with crane's dependencies (`python`, default python3). A host
`local:DIR` stands in DIR for the home, with no ssh (deploy's own stand-in).
"""

import json
import shlex
import subprocess
import tempfile
from pathlib import Path

from crane.jobs import local
from crane.jobs.runner import RunnerError

CRANE_REPO = 'crane_ml'


class Runner:
    """Options: host (required), root (default .cache/crane/jobs under the host's home), python (default python3),
    parallel (default 1), poll_s (wait's poll, default 10)."""

    def __init__(self, name='ssh', options=None):
        from crane.deploy import transport
        opts = dict(options or {})
        self.name = name
        if not opts.get('host'):
            raise RunnerError(f'runner {name}: no host', f'set host: under runners: {name}: in runners.yaml')
        self.host = str(opts.pop('host'))
        self.root = str(opts.pop('root', '.cache/crane/jobs')).strip('/')
        self.python = str(opts.pop('python', 'python3'))
        self.parallel = int(opts.pop('parallel', 1))
        self.poll_s = float(opts.pop('poll_s', 10.0))
        if opts:
            raise RunnerError(f'runner {name}: unknown option {sorted(opts)[0]!r} (host, root, python, parallel, '
                              'poll_s)')
        self.t = transport(self.host)

    # ---- the host ----------------------------------------------------------------------------------------------

    def _run(self, script, what, timeout=600):
        try:
            proc = self.t.run(script, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RunnerError(f'{self.host} did not answer in {timeout} s ({what})', f'ssh {self.host} true') from None
        if proc.returncode:
            tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-1:] or [f'exit {proc.returncode}']
            raise RunnerError(f'{what} on {self.host}: {tail[0]}', f'ssh {self.host} true   (keys, host name)')
        return proc.stdout

    def _driver(self, plan, verb, *args):
        """`python -m crane.jobs.local VERB PLAN ARGS` on the host from the shipped crane; its JSON answer."""
        crane = next(r['url'] for r in plan['repos'] if r['name'] == CRANE_REPO)
        script = (f'cd ~ && PYTHONPATH={crane} {shlex.quote(self.python)} -m crane.jobs.local {verb} '
                  f'{self._plan_rel(plan)} ' + ' '.join(shlex.quote(str(a)) for a in args))
        return json.loads(self._run(script, f'crane.jobs.local {verb}').strip().splitlines()[-1])

    def _plan_rel(self, plan):
        return f'{self.root}/{plan["study"]}/jobs/plan.json'

    # ---- the runner ----------------------------------------------------------------------------------------------

    def ship(self, repos):
        from crane.jobs.compile import sparse_dirs
        out = []
        for r in repos:
            rel = f'{self.root}/src/{r["name"]}-{r["ref"][:12]}'
            there = self._run(f'test -f {rel}/.crane-ref && echo yes || true', 'ship').strip() == 'yes'
            if not there:
                spec = sparse_dirs(r['url']) if r['name'] == CRANE_REPO else []
                with tempfile.TemporaryDirectory(prefix='crane-ship-') as tmp:
                    archive = subprocess.Popen(['git', '-C', r['url'], 'archive', '--format=tar', r['ref'], '--',
                                                *(spec or ['.'])], stdout=subprocess.PIPE)
                    untar = subprocess.run(['tar', '-x', '-C', tmp], stdin=archive.stdout, capture_output=True)
                    archive.stdout.close()
                    if archive.wait() or untar.returncode:
                        raise RunnerError(f'git archive {r["name"]}@{r["ref"][:12]} failed',
                                          f'git -C {r["url"]} archive {r["ref"][:12]}')
                    Path(tmp, '.crane-ref').write_text(r['ref'] + '\n')
                    self._run(f'mkdir -p {rel}', 'ship')
                    sent = self.t.send(f'{tmp}/', f'{rel}/')
                    if sent.returncode:
                        raise RunnerError(f'rsync {r["name"]} to {self.host}: {sent.stderr.strip()[-200:]}',
                                          f'ssh {self.host} true   (and rsync on both ends)')
            out.append({**r, 'url': f'~/{rel}'})
        return out

    def submit(self, plan):
        doc = {k: v for k, v in plan.items() if k != 'path'}
        rel = self._plan_rel(plan)
        with tempfile.TemporaryDirectory(prefix='crane-plan-') as tmp:
            Path(tmp, 'plan.json').write_text(json.dumps(doc, indent=1) + '\n')
            self._run(f'mkdir -p {rel.rsplit("/", 1)[0]}', 'submit')
            sent = self.t.send(f'{tmp}/plan.json', rel)
            if sent.returncode:
                raise RunnerError(f'rsync the plan to {self.host}: {sent.stderr.strip()[-200:]}')
        return {'states': self._driver(plan, 'submit', '--parallel', self.parallel)}

    def wait(self, plan, timeout):
        return local.wait(self.status, plan, timeout, self.poll_s)

    def status(self, plan):
        return self._driver(plan, 'status')

    def cancel(self, plan, ids):
        return self._driver(plan, 'cancel', *ids)

    def artifacts(self, plan, job):
        here = Path(plan['path']).parent / self.name / job['id']
        here.mkdir(parents=True, exist_ok=True)
        got = self.t.pull(f'{self.root}/{plan["study"]}/jobs/local/{job["id"]}/', f'{here}/')
        if got.returncode:
            return {'status': 'missing', 'source': f'ssh {self.host}: {(got.stderr or "").strip()[-120:]}'}
        return local.run_dir_artifacts(here, f'ssh {self.host}')
