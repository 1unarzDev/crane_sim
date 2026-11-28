"""Course configs (config/courses/<family>.yaml) and the one command that turns one into every tier's course.

    crane course gen config/courses/roboboat_2026.yaml [--seeds 0:5]

A course config says how a family's courses are generated (tasks and their ranges, boundary, vessel, sampling,
constraint toggles) and how each tier gets them (its `tiers:` block). The generator is the C# in
Assets/Scripts/Course, run here through coursegen (Tools/RoboBoat/cli, dotnet) and in the Unity player itself; both
read the same file, so a seed is the same course everywhere. `consume:` per tier:
  truth     reads course files from `out` (crane course gen writes them)
  replay    rebuilds the world from a course file in `out` (crane course gen writes them)
  generate  builds it from the config and seed itself (the player: --crane-course-config CONFIG --crane-course-seed N)

Stdlib only (crane sim's T1 path imports it). Family-agnostic: nothing here knows a task.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from crane import miniyaml, output, paths, select

COURSES = paths.CONFIG / 'courses'
CLI = paths.ROOT / 'Tools' / 'RoboBoat' / 'cli'
SOURCES = ('Assets/Scripts/Course/Core', 'Assets/Scripts/Course/RoboBoat/Tasks', 'Tools/RoboBoat/cli/Program.cs')
CONSUME = ('truth', 'replay', 'generate')
WRITES = ('truth', 'replay')


class CourseError(ValueError):
    """A bad course config or command; the message names the fix."""


def resolve(ref):
    """A config path, or a family name in config/courses (NAME.yaml)."""
    p = Path(str(ref)).expanduser()
    if p.suffix in ('.yaml', '.yml') or p.is_file():
        if not p.is_file():
            raise CourseError(f'no course config {p}; list them: ls {COURSES}')
        return p.resolve()
    named = COURSES / f'{ref}.yaml'
    if not named.is_file():
        raise CourseError(f'no course config for {ref!r} ({named}); list them: ls {COURSES}')
    return named


class Config:
    """One course config: its path, sha256 (of the file's bytes, as the C# loader) and document."""

    def __init__(self, ref):
        self.path = resolve(ref)
        raw = self.path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        try:
            self.doc = miniyaml.safe_load(raw.decode())
        except ValueError as error:
            raise CourseError(f'{self.path}: {error}') from None
        if not isinstance(self.doc, dict) or not self.doc.get('name'):
            raise CourseError(f'{self.path}: a course config is a mapping with a name')
        self.name = self.doc['name']
        self.world = self.doc.get('world') or {'kind': 'course'}
        self.tiers = self.doc.get('tiers') or {}
        for tier, spec in self.tiers.items():
            consume = (spec or {}).get('consume')
            if consume not in CONSUME:
                raise CourseError(f'{self.path}: tiers.{tier}.consume is {consume!r}; one of {", ".join(CONSUME)}')
            if consume in WRITES and not spec.get('out'):
                raise CourseError(f'{self.path}: tiers.{tier} consumes {consume} files, so it needs out: DIR')

    def out(self, tier):
        """The folder a tier reads its course files from (None for a tier that generates its own)."""
        spec = self.tiers.get(tier) or {}
        return (paths.ROOT / spec['out']).resolve() if spec.get('consume') in WRITES else None

    def seeds(self, text=None):
        """--seeds TEXT, else the config's sampling.seeds (a list of N and 'A:B')."""
        if text is not None:
            return select.parse_seeds(text)
        given = (self.doc.get('sampling') or {}).get('seeds')
        if not given:
            raise CourseError(f'{self.path}: no sampling.seeds; give --seeds A:B')
        return select.parse_seeds(','.join(str(s) for s in (given if isinstance(given, list) else [given])))

    def pool(self):
        """A pool world's (length, width, start_m); CourseError for a course world."""
        if self.world.get('kind') != 'pool':
            raise CourseError(f'{self.path}: world kind is {self.world.get("kind")!r}, not pool')
        length, width = (float(v) for v in self.world['size'])
        return length, width, float(self.world.get('start_m', 0.0))


def apply_constraints(spec, doc):
    """A constraint spec (dict) with a config document's constraints.off / limits applied (the C# loader's twin)."""
    k = (doc or {}).get('constraints') or {}
    off, limits = list(k.get('off') or []), dict(k.get('limits') or {})
    if not off and not limits:
        return spec
    ids = {r['id'] for r in spec['rows']}
    unknown = [i for i in off + list(limits) if i not in ids]
    if unknown:
        raise CourseError(f'constraints: no row {unknown[0]!r} in the family spec')
    rows = [{**r, 'limit': limits.get(r['id'], r.get('limit'))} for r in spec['rows'] if r['id'] not in off]
    return {**spec, 'rows': rows}


# ---- coursegen: the C# generator outside Unity ------------------------------------------------------------------

def source_sha():
    h = hashlib.sha256()
    for top in SOURCES:
        p = paths.ROOT / top
        for f in sorted([p] if p.is_file() else p.rglob('*.cs')):
            h.update(str(f.relative_to(paths.ROOT)).encode() + b'\0' + f.read_bytes())
    return h.hexdigest()[:16]


def _framework():
    sdks = subprocess.run(['dotnet', '--list-sdks'], capture_output=True, text=True, check=True).stdout.split()
    majors = sorted({int(v.split('.')[0]) for v in sdks if v[:1].isdigit()})
    if not majors:
        raise RuntimeError('coursegen: no .NET SDK installed')
    return 'net10.0' if 10 in majors else f'net{majors[-1]}.0'


def build():
    """coursegen.dll, built once per generator source into ~/.cache/crane/coursegen/<sha>. Without a 10.x SDK the
    newest installed SDK builds it for its own framework (outside the cli folder, so global.json does not pin it)."""
    out = paths.HOME / '.cache' / 'crane' / 'coursegen' / source_sha()
    dll = out / 'coursegen.dll'
    if not dll.exists():
        tfm = _framework()
        proj = str(CLI / 'coursegen.csproj')
        for verb in (['restore', proj], ['build', '--no-restore', proj, '-c', 'Release', '-o', str(out)]):
            subprocess.run(['dotnet', *verb, f'-p:TargetFramework={tfm}'], cwd=tempfile.gettempdir(),
                           check=True, capture_output=True)
    return dll


def unity_dll():
    """The Unity editor's UnityEngine.CoreModule.dll that coursegen references ($UnityManaged overrides the folder)."""
    managed = os.environ.get('UnityManaged')
    if not managed:
        version = re.search(r'm_EditorVersion: (\S+)', paths.PROJECT_VERSION.read_text())
        managed = paths.HOME / 'Unity' / 'Hub' / 'Editor' / version.group(1) / 'Editor' / 'Data' / 'Managed'
    return Path(managed) / 'UnityEngine' / 'UnityEngine.CoreModule.dll'


def available():
    """Whether coursegen can run here: dotnet, its sources, and a build (cached, or buildable with the Unity dll)."""
    try:
        if not shutil.which('dotnet') or not all((paths.ROOT / s).exists() for s in SOURCES):
            return False
        return (paths.HOME / '.cache' / 'crane' / 'coursegen' / source_sha() / 'coursegen.dll').exists() \
            or unity_dll().is_file()
    except OSError:
        return False


def _coursegen(args):
    run = subprocess.run(['dotnet', str(build()), '--root', str(paths.ROOT), *args], capture_output=True, text=True,
                         env={**os.environ, 'DOTNET_ROLL_FORWARD': 'Major'})
    if run.returncode != 0:
        lines = run.stderr.strip().splitlines()
        failed = [line for line in lines if 'CRANE_COURSE_FAILED' in line]
        raise RuntimeError((failed or lines or [f'coursegen exit {run.returncode}'])[-1])
    return run


def _runs(seeds):
    """Seeds as contiguous [from, to) runs, in order."""
    runs = []
    for s in seeds:
        if runs and runs[-1][1] == s:
            runs[-1][1] = s + 1
        else:
            runs.append([s, s + 1])
    return runs


def generate(config, seeds, folder, keep=False, mode=None, sets=()):
    """The truths of CONFIG for SEEDS written to FOLDER as <family>-s<N>.json; keep=True leaves existing files.
    mode (default: the config's sampling.mode) and sets ['task.param=value'] as coursegen takes them."""
    config = config if isinstance(config, Config) else Config(config)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    extra = (['--mode', mode] if mode else []) + [w for kv in sets for w in ('--set', kv)]
    with tempfile.TemporaryDirectory() as tmp:
        for a, b in _runs(seeds):
            _coursegen(['--config', str(config.path), '--seeds', f'{a}:{b}', '--out', tmp, *extra])
        for s in seeds:
            f = Path(tmp) / f'{config.name}-s{s}.json'
            json.loads(f.read_text())
            if not (keep and (folder / f.name).exists()):
                shutil.copyfile(f, folder / f.name)
                written.append(folder / f.name)
    return written


def truth(family, seed, sets, out):
    """Write the course truth of (family, seed, sets ['task.param=value']) to OUT, as the player would build it."""
    config = Config(family)
    args = ['--config', str(config.path), '--seed', str(seed), '--out', str(out)]
    for kv in sets or ():
        args += ['--set', kv]
    _coursegen(args)


def player_args(config, seed):
    """The flags that make the Unity player build this config's course for SEED."""
    config = config if isinstance(config, Config) else Config(config)
    return ['--crane-course-config', str(config.path), '--crane-course-family', config.name,
            '--crane-course-seed', str(seed)]


# ---- crane course gen -------------------------------------------------------------------------------------------

def gen_main(args):
    """crane course gen CONFIG [--seeds S]: every tier's course files from one config."""
    out = getattr(args, 'output', None) or output.Output.of(args)
    fix = 'crane course gen config/courses/roboboat_2026.yaml [--seeds 0:5]'
    try:
        config = Config(args.config)
        seeds = config.seeds(args.seeds)
    except (CourseError, select.SelectError) as error:
        return out.usage('course gen', str(error), fix)
    folders = {}
    for tier in config.tiers:
        if config.out(tier) is not None:
            folders.setdefault(config.out(tier), []).append(tier)
    tiers = {}
    for tier, spec in config.tiers.items():
        row = {'consume': spec['consume']}
        if config.out(tier) is not None:
            row['out'] = str(config.out(tier))
        else:
            row['player_args'] = player_args(config, '{seed}')
        tiers[tier] = row
    doc = {'schema': 'crane.course.gen/1', 'config': str(config.path), 'config_sha256': config.sha256,
           'family': config.name, 'seeds': seeds, 'tiers': tiers}
    if out.dry_run:
        if not out.doc({**doc, 'dry_run': True}):
            out.say(f'crane course gen (dry run): {config.name} seeds {_seed_text(seeds)}, nothing written')
            for tier, row in tiers.items():
                out.say(f"  {tier:8} {row['consume']:9} {row.get('out') or ' '.join(row['player_args'])}")
        return output.OK
    if not available():
        return out.fail('course gen', 'coursegen needs dotnet and the Unity editor (its UnityEngine.CoreModule.dll)',
                        'crane doctor')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            generate(config, seeds, tmp)
            made = {s: json.loads((Path(tmp) / f'{config.name}-s{s}.json').read_text()) for s in seeds}
            for folder in folders:
                folder.mkdir(parents=True, exist_ok=True)
                for s in seeds:
                    shutil.copyfile(Path(tmp) / f'{config.name}-s{s}.json', folder / f'{config.name}-s{s}.json')
    except (RuntimeError, subprocess.CalledProcessError) as error:
        detail = getattr(error, 'stderr', None)
        return out.fail('course gen', f'coursegen failed: {(detail or str(error)).strip()[-300:]}')
    doc['truths'] = {str(s): t['generator']['truth_sha256'] for s, t in made.items()}
    if not out.doc(doc):
        out.say(f'crane course gen: {config.name} ({config.path.name}, sha256 {config.sha256[:12]}), '
                f'{len(seeds)} seeds {_seed_text(seeds)}')
        for tier, row in tiers.items():
            where = (f"{row['out']} ({len(seeds)} files)" if 'out' in row
                     else 'builds it itself: ' + ' '.join(row['player_args']))
            out.say(f"  {tier:8} {row['consume']:9} {where}")
        for s, sha in doc['truths'].items():
            out.say(f'  seed {s:>4}  truth {sha[:16]}')
    return output.OK


def _seed_text(seeds):
    return ','.join(f'{a}:{b}' if b - a > 1 else str(a) for a, b in _runs(seeds))


if __name__ == '__main__':      # python3 -m crane.course CONFIG [SEEDS]
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('config')
    ap.add_argument('--seeds')
    ns = ap.parse_args()
    ns.json = ns.quiet = ns.dry_run = False
    sys.exit(gen_main(ns))
