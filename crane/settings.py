"""This machine's crane settings: ~/.config/crane/crane.yaml (CRANE_CONFIG moves it). Nothing is set by default and
crane works without the file; each key names something a team or this machine supplies, and its env var wins.

    stacks: [~/ws/src/team_pkg/config/crane]   # team stack files: dirs of NAME.yaml, or files (CRANE_STACKS, : separated)
    tests_file: ~/ws/src/team_pkg/config/tests.yaml   # crane run --astro-test's tests file (CRANE_TESTS_FILE)
    host_registry: ~/ws/profiles     # crane deploy's robot guard: */devices.yaml list hosts and roles (CRANE_HOST_REGISTRY)
    sim: {default: SIM, display: auto}   # crane sim use (crane/sim/recipe.py)

Values expand ~ and $VARS. Stdlib only.
"""

import os
from pathlib import Path

from crane import miniyaml

ENV = {'stacks': 'CRANE_STACKS', 'tests_file': 'CRANE_TESTS_FILE', 'host_registry': 'CRANE_HOST_REGISTRY'}


def user_dir():
    return Path(os.environ.get('HOME') or Path.home()) / '.config' / 'crane'


def path():
    return Path(os.environ.get('CRANE_CONFIG') or user_dir() / 'crane.yaml')


def load():
    """The whole file as a mapping ({} without one); ValueError naming the file when it is not a mapping."""
    p = path()
    try:
        doc = miniyaml.safe_load(p.read_text()) or {}
    except OSError:
        return {}
    except ValueError as error:
        raise ValueError(f'{p}: {error}') from None
    if not isinstance(doc, dict):
        raise ValueError(f'{p}: want a mapping of settings')
    return doc


def expand(text):
    return os.path.expanduser(os.path.expandvars(str(text)))


def get(key):
    """KEY's value: its env var when set, else the file's; None when neither names it."""
    var = ENV.get(key)
    if var and os.environ.get(var):
        return os.environ[var]
    try:
        return load().get(key)
    except ValueError:
        return None


def path_of(key):
    """KEY as one path (expanded), or None when unset."""
    value = get(key)
    return Path(expand(value)) if value else None


def paths_of(key):
    """KEY as a list of paths (an env var splits on os.pathsep; the file gives one path or a list)."""
    value = get(key)
    if not value:
        return []
    items = value.split(os.pathsep) if isinstance(value, str) else list(value)
    return [Path(expand(v)) for v in items if v]
