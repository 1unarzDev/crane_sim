"""The install record: what kind of crane this is and what it was installed with, the one thing crane update and
crane doctor key off. install.sh (and install.ps1) write it; nothing else does.

    python3 -m crane.install record --kind dev|release|cluster [--components core,player]
    python3 -m crane.install show
    python3 -m crane.install desktop          # the desktop entry (Linux) that opens the sim window

~/.local/share/crane/install.json (%LOCALAPPDATA%\\crane\\install.json on Windows): {schema: crane.install/1, kind,
version, commit, player, os, components, tools: {name: {path, version}}}. The tools each component needs are data
(config/tools.yaml); missing() names the ones this machine lacks now, with their fix. Stdlib only.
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


def build_record(kind, components):
    from crane import __version__
    if kind not in KINDS:
        raise ValueError(f'kind {kind!r}: one of {", ".join(KINDS)}')
    components = sorted({'core', *components})
    return {'schema': SCHEMA, 'kind': kind, 'version': __version__, 'commit': _commit(), 'player': _player(),
            'os': {'name': os_name(), 'release': platform.release(), 'machine': platform.machine()},
            'components': components, 'tools': tools(components)}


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
    sub.add_parser('show')
    sub.add_parser('desktop')
    a = ap.parse_args(argv)
    if a.cmd == 'record':
        path = write(build_record(a.kind, [c for c in a.components.split(',') if c]))
        print(f'install: record {path}')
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
