"""The install record: what kind of crane this is and what it was installed with, the one thing crane update and
crane doctor key off. install.sh (and install.ps1) write it; nothing else does.

    python3 -m crane.install record --kind dev|release|cluster [--components core,player] [--crane PATH] [--inactive]
    python3 -m crane.install show
    python3 -m crane.install desktop          # the desktop entry (Linux) that opens the sim window

~/.local/share/crane/install.json (%LOCALAPPDATA%\\crane\\install.json on Windows): {schema: crane.install/1, kind,
version, commit, crane, root, player, os, components, tools: {name: {path, version}}, installs: {KIND: {crane, root,
version, commit, components}}}. The top level is the active install (the one `crane` on PATH runs, as install.sh
linked it); installs holds every install on this machine, so a git checkout (dev) and a release live side by side
and crane doctor names both. Recording the active one also points ~/.local/share/crane/root at its files (the
checkout, or the wheel's bundled root): host tools find crane's help.yaml there, whichever install it is.
The tools each component needs are data (config/tools.yaml); missing() names the ones this machine lacks now, with
their fix. Stdlib only.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from crane import miniyaml, paths

KINDS = ('dev', 'release', 'cluster')
SCHEMA = 'crane.install/1'


def os_name():
    return 'windows' if os.name == 'nt' else 'macos' if sys.platform == 'darwin' else 'linux'


def data_dir():
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA') or paths.HOME / 'AppData' / 'Local') / 'crane'
    return paths.HOME / '.local' / 'share' / 'crane'


def record_path():
    return data_dir() / 'install.json'


def root_link():
    """The link to the active install's root (help.yaml, config, a checkout's Builds) for host tools."""
    return data_dir() / 'root'


def this_crane():
    """This install's crane program: beside the interpreter (a checkout's .venv/bin, a uv tool's bin)."""
    return Path(sys.executable).parent / ('crane.exe' if os.name == 'nt' else 'crane')


def _real(path):
    try:
        return Path(path).expanduser().resolve()
    except (OSError, RuntimeError, TypeError):
        return None


def tools_table():
    """{component: {tool: spec}} from config/tools.yaml."""
    try:
        return miniyaml.safe_load((paths.CONFIG / 'tools.yaml').read_text()) or {}
    except (OSError, ValueError):
        return {}


def _applies(spec):
    return not spec.get('os') or os_name() in spec['os']


def _exe(name, spec):
    return ((spec.get(os_name()) or {}).get('exe')) or name


def _version(path):
    try:
        out = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = (out.stdout or out.stderr).strip().splitlines()[:1]
    return line[0][:80] if line else None


def tools(components):
    """{tool: {path, version}} for the tools the components need that are here (path None: not found)."""
    found = {}
    for comp in ['core', *[c for c in components if c != 'core']]:
        for name, spec in (tools_table().get(comp) or {}).items():
            if name in found or not _applies(spec or {}):
                continue
            path = shutil.which(_exe(name, spec or {}))
            found[name] = {'path': path, 'version': _version(path) if path else None}
    return found


def missing(components=None):
    """[(tool, component, optional, why, hint)] the components need and this machine lacks now."""
    rec = read()
    components = components if components is not None else (rec or {}).get('components') or ['core']
    out, seen = [], set()
    for comp in ['core', *[c for c in components if c != 'core']]:
        for name, spec in (tools_table().get(comp) or {}).items():
            spec = spec or {}
            if name in seen or not _applies(spec):
                continue
            seen.add(name)
            if not shutil.which(_exe(name, spec)):
                out.append((name, comp, bool(spec.get('optional')), spec.get('why', ''),
                            (spec.get('hint') or {}).get(os_name(), '')))
    return out


def _commit():
    if not paths.IS_CHECKOUT:
        return None
    try:
        out = subprocess.run(['git', '-C', str(paths.ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def _player():
    from crane import update
    state = update.store_state()
    cur = state.get('current')
    if not cur:
        return None
    sha = Path(state['store']) / cur / '.sha256'
    return {'name': cur, 'sha256': sha.read_text().split()[0] if sha.is_file() else None}


def _root_of(crane):
    """The checkout a dev crane (ROOT/.venv/bin/crane) belongs to, else None."""
    real = _real(crane)
    if real and real.parent.parent.name == '.venv' and (real.parents[2] / 'pyproject.toml').is_file():
        return real.parents[2]
    return None


def build_record(kind, components, crane=None):
    """The record of an install: this one, or (CRANE) another crane on this machine, asked for its --version."""
    from crane import __version__
    if kind not in KINDS:
        raise ValueError(f'kind {kind!r}: one of {", ".join(KINDS)}')
    components = sorted({'core', *components})
    crane = Path(crane).expanduser() if crane else this_crane()
    own = _real(crane) == _real(this_crane())
    if own:
        version, commit, root = __version__, _commit(), paths.ROOT
    else:
        words = (_version(str(crane)) or '').split()
        version = words[1] if len(words) > 1 and words[0] == 'crane' else None
        commit, root = None, _root_of(crane)
    return {'schema': SCHEMA, 'kind': kind, 'version': version, 'commit': commit, 'crane': str(crane),
            'root': str(root) if root else None, 'player': _player(),
            'os': {'name': os_name(), 'release': platform.release(), 'machine': platform.machine()},
            'components': components, 'tools': tools(components)}


ENTRY = ('crane', 'root', 'version', 'commit', 'components')


def register(kind, components, crane=None, active=True, path=None):
    """Record an install in installs; ACTIVE (the one `crane` on PATH runs) also becomes the top level and the root
    link. A record from before installs (one install) keeps that install as an entry. Returns the record's path."""
    old = read(path) or {}
    rec = build_record(kind, components, crane)
    installs = dict(old.get('installs') or {})
    if old.get('kind') and old['kind'] not in installs:
        installs[old['kind']] = {k: old.get(k) for k in ENTRY}
    installs[kind] = {k: rec.get(k) for k in ENTRY}
    top = rec if active or not old.get('kind') else {k: v for k, v in old.items() if k != 'installs'}
    out = write({**top, 'installs': installs}, path)
    if active and path is None and rec.get('root'):
        link_root(rec['root'])
    return out


def link_root(root, link=None):
    """Point the root link at ROOT (a symlink; nothing where symlinks are not allowed)."""
    link = Path(link or root_link())
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        tmp = link.with_name(link.name + '.tmp')
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(root, target_is_directory=True)
        tmp.replace(link)
    except OSError:
        return None
    return link


def installs(rec=None):
    """{kind: entry} of every install the record knows (a record from before installs: its one install)."""
    rec = read() if rec is None else rec
    if not rec:
        return {}
    found = dict(rec.get('installs') or {})
    if rec.get('kind') and rec['kind'] not in found:
        found[rec['kind']] = {k: rec.get(k) for k in ENTRY}
    return found


def kind_of(crane, rec=None):
    """The kind of the install whose crane is CRANE (paths compared resolved), else None."""
    real = _real(crane)
    return next((k for k, e in installs(rec).items() if e.get('crane') and _real(e['crane']) == real), None)


def on_path():
    """The crane a shell runs (`crane` on PATH), else ~/.local/bin/crane when it exists, else None."""
    found = shutil.which('crane')
    if not found and (paths.HOME / '.local' / 'bin' / 'crane').exists():
        found = str(paths.HOME / '.local' / 'bin' / 'crane')
    return found


def this_kind(rec=None):
    """This install's kind: as recorded for this crane, else dev in a checkout, else release."""
    return kind_of(this_crane(), rec) or ('dev' if paths.IS_CHECKOUT else 'release')


def write(rec, path=None):
    path = Path(path or record_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(rec, indent=1) + '\n')
    tmp.replace(path)
    return path


def read(path=None):
    try:
        doc = json.loads(Path(path or record_path()).read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get('schema') == SCHEMA else None


def desktop_entry(crane):
    """The Linux desktop entry: opens this machine's sim (crane sim use, else the device's default) in a window."""
    return '\n'.join(['[Desktop Entry]', 'Type=Application', 'Name=CRANE sim',
                      'Comment=Open the CRANE simulator in a window', f'Exec={crane} sim up --display window',
                      'Terminal=true', 'Categories=Science;Simulation;', 'Icon=applications-science', ''])


def install_desktop(crane=None):
    crane = crane or shutil.which('crane') or str(paths.HOME / '.local' / 'bin' / 'crane')
    path = paths.HOME / '.local' / 'share' / 'applications' / 'crane.desktop'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(desktop_entry(crane))
    return path


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='python3 -m crane.install')
    sub = ap.add_subparsers(dest='cmd', required=True)
    rec = sub.add_parser('record')
    rec.add_argument('--kind', choices=KINDS, required=True)
    rec.add_argument('--components', default='core')
    rec.add_argument('--crane', help='another install\'s crane to record (default: this one)')
    rec.add_argument('--inactive', action='store_true', help='record it beside the active install, not as it')
    sub.add_parser('show')
    sub.add_parser('desktop')
    a = ap.parse_args(argv)
    if a.cmd == 'record':
        path = register(a.kind, [c for c in a.components.split(',') if c], a.crane, active=not a.inactive)
        print(f'install: record {path}' + (f' ({a.kind}, beside the active install)' if a.inactive else
                                           f' ({a.kind}, active)'))
    elif a.cmd == 'show':
        doc = read()
        if not doc:
            print(f'install: no record at {record_path()}', file=sys.stderr)
            return 1
        print(json.dumps(doc, indent=1))
    else:
        print(f'install: desktop entry {install_desktop()}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
