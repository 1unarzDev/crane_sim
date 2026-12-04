"""The software beside a sim's world: a stack lays its T2 and T1 sections over the domain's tiers.T2 and tiers.T1.sim.

    cfg = stacks.apply(player.load_domain('boat'), stacks.choose(cfg, 'auto')[0])

A stack is a file NAME.yaml (``about``, ``domains``, ``T2``, ``T1``; Docs/Sim.md "Plug in a team's stack"). crane
looks for them on the stack path: CRANE_STACKS (``:`` separated) or ``stacks:`` in ~/.config/crane/crane.yaml
(crane/settings.py), each a dir of stack files or one file, then crane's own config/stacks:

- bridge: crane's own ROS-TCP endpoint the player talks to, or the T1 node alone; bring your own nodes.
- none: the T2 player alone, no ROS side (built in, no file).
- a team's stack (its container, launch, mounts, host tooling) comes from the team's repo on the stack path. A file
  with ``domains: [D, ...]`` serves only those domains; the domain's ``stacks.NAME`` may add keys over any file.

``auto`` is the domain's ``stacks.default`` resolved on this machine: the first team stack whose host checkout is
here, else bridge.
"""

import copy
from pathlib import Path

from crane import miniyaml, paths, settings


class StackError(ValueError):
    pass


def _spec(cfg):
    return dict(cfg.get('stacks') or {})


def search_path():
    """The dirs and files stack files are looked for in, the user's first, crane's own last."""
    return [*settings.paths_of('stacks'), paths.CONFIG / 'stacks']


def files():
    """{name: path} of every stack file on the stack path (the first of a name wins)."""
    out = {}
    for entry in search_path():
        found = sorted(entry.glob('*.yaml')) if entry.is_dir() else [entry] if entry.is_file() else []
        for path in found:
            out.setdefault(path.stem, path)
    return out


def _load(path):
    try:
        doc = miniyaml.safe_load(Path(path).read_text()) or {}
    except OSError:
        return {}
    except ValueError as error:
        raise StackError(f'{path}: {error}') from None
    return doc if isinstance(doc, dict) else {}


def _file(name):
    path = files().get(name)
    return _load(path) if path else {}


def _serves(doc, cfg):
    want = doc.get('domains')
    return not want or cfg.get('name') in want


def team(cfg):
    """The stack files on the user's stack path that serve this domain (crane's own are not teams')."""
    own = paths.CONFIG / 'stacks'
    return [name for name, path in files().items() if path.parent != own and _serves(_load(path), cfg)]


def allowed(cfg):
    """The stacks this domain can run: the teams' found here, then the domain's own list (crane's)."""
    spec = _spec(cfg)
    mine = [str(s) for s in spec.get('allowed') or [k for k in spec if k not in ('default', 'allowed', 'legacy')]]
    return list(dict.fromkeys([*team(cfg), *mine])) if spec else []


def about(name):
    return 'the 3-D world alone, no ROS' if name == 'none' else str(_file(name).get('about') or name)


def sections(cfg, name):
    """The stack's {T2: {...}, T1: {...}}: its file with the domain's stacks.NAME over it."""
    base = _file(name)
    mine = _spec(cfg).get(name) or {}
    return {t: {**(base.get(t) or {}), **(mine.get(t) or {})} for t in ('T2', 'T1')}


def here(cfg, name):
    """The stack's host checkout (T2.host.dock) exists on this machine; a stack without one is always here."""
    from crane.sim import config
    t2 = sections(cfg, name)['T2']
    if not (t2.get('host') or {}).get('dock'):
        return True
    d = config.dock(t2)
    return bool(d and Path(d).is_dir())


def choose(cfg, wanted=None):
    """(stack, why) for WANTED (None or auto: the domain's default, resolved on this machine)."""
    names = allowed(cfg)
    if not names:
        return None, 'the domain names no stacks'
    wanted = wanted or str(_spec(cfg).get('default') or 'auto')
    if wanted == 'auto':
        for name in team(cfg):
            if here(cfg, name):
                return name, f'auto: the {name} stack\'s checkout is here'
        if 'bridge' in names:
            return 'bridge', 'auto: no team stack here'
        return names[0], 'auto: the domain\'s first'
    if wanted not in names:
        raise StackError(f"domain {cfg.get('name', '?')} has no stack {wanted!r}; stacks: auto, {', '.join(names)} "
                         '(a team stack comes from the stack path: CRANE_STACKS or stacks: in ~/.config/crane/crane.yaml)')
    return wanted, None


def apply(cfg, name):
    """CFG with stack NAME laid over tiers.T2 and tiers.T1.sim (a copy; a domain without stacks is returned as is)."""
    if not name or not _spec(cfg):
        return cfg
    out = copy.deepcopy(cfg)
    tiers = out.setdefault('tiers', {})
    sec = sections(cfg, name)
    if name == 'none':
        sec = {'T2': {'ros': {}, 'host': {}, 'next_up': [], 'next_down': []}, 'T1': {}}
    if tiers.get('T2'):
        tiers['T2'] = {**tiers['T2'], **sec['T2'], 'stack': name}
    t1 = (tiers.get('T1') or {}).get('sim')
    if t1 is not None:
        tiers['T1']['sim'] = {**t1, **sec['T1'], 'stack': name}
    return out
