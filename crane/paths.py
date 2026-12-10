"""Where crane's tools live in this checkout. Every path the verbs exec is named once, here."""

import os
from pathlib import Path

# The files crane reads at run time, relative to the checkout. A wheel carries them as crane/_root/ in the same
# layout (setup.py copies them), so a release install (no clone) resolves ROOT there; a checkout is unchanged.
BUNDLE = ('help.yaml', 'config', 'bin/heavy', 'docker/bridge', 'crane/sim/t1node.py', 'Tools/Characterization/plant.py',
          'Tools/Characterization/profiles', 'Tools/Characterization/states')
CHECKOUT = Path(__file__).resolve().parent.parent
ROOT = CHECKOUT if (CHECKOUT / 'config' / 'domains').is_dir() else Path(__file__).resolve().parent / '_root'
IS_CHECKOUT = (ROOT / '.git').exists() or (ROOT / 'Assets').is_dir()    # a clone, or an exported source tree
CONFIG = ROOT / 'config'
DOMAINS = CONFIG / 'domains'
SIM_UP = ROOT / 'Tools' / 'Sim' / 'sim_up'
HEAVY = ROOT / 'bin' / 'heavy'
COURSE = ROOT / 'Tools' / 'Sim'                         # generate.sh, validate.py, render.py
BENCH = ROOT / 'Tools' / 'Bench'                  # run_worker.sh, sweep_workers.sh (the player bench)
BUILDS = ROOT / 'Builds'
PLAYER_BUILD = BUILDS / 'CRANE-Worker'                  # what `crane build player` writes
PROJECT_VERSION = ROOT / 'ProjectSettings' / 'ProjectVersion.txt'
HOME = Path.home()
USER_CONFIG = HOME / '.config' / 'crane'
PLAYER_STORE = HOME / '.local' / 'share' / 'crane' / 'player'   # <commit12>/ per player, current and prev links


def player_candidates():
    """Players in the order sim_up tries them (CRANE_PLAYER; a checkout's own build and the phase-1 link before the
    installed ones; a release's installed player first, so a stale phase-1 link never wins over it), then prev."""
    out = [Path(p) for p in [os.environ.get('CRANE_PLAYER')] if p]
    local = [PLAYER_BUILD / 'CRANE.x86_64', HOME / '.cache' / 'crane-phase1' / 'player' / 'CRANE.x86_64']
    installed = [store_player('current')]
    out += [*local, *installed] if IS_CHECKOUT else [*installed, *local]
    out += [store_player('prev')]
    return [p for p in out if p]


def store_player(link='current'):
    """The player executable a store link names (a symlink, or a Windows pointer file), else None."""
    p = PLAYER_STORE / link
    exe = 'CRANE.exe' if os.name == 'nt' else 'CRANE.x86_64'
    if p.is_file() and not p.is_symlink():
        name = p.read_text().strip()
        return PLAYER_STORE / name / exe if name else None
    return p / exe


def fit_out(bundle):
    """Where `crane fit` writes by default: BUNDLE's dir/<stem>.fit/, else ~/.cache/crane/fit/<stem>/ when that is not writable."""
    bundle = Path(bundle).expanduser()
    stem = bundle.name.split('.')[0]
    beside = bundle.parent / f'{stem}.fit'
    probe = beside if beside.exists() else bundle.parent
    if os.access(probe, os.W_OK | os.X_OK) and (beside.is_dir() or not beside.exists()):
        return beside
    return Path.home() / '.cache' / 'crane' / 'fit' / stem
