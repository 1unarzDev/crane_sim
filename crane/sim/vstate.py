"""A sim's robot side runs with the corrections its plant was fitted beside.

A sim file's ``vessel_state: PATH`` (repo-relative) names a vessel's astro state file (e.g. the boat's
hardware.yaml). On up, its correction keys are copied into the sim's own state file, the one the host exports as
ASTRO_STATE (astro's sim profile: ~/.config/mhseals/hardware_sim.yaml), so the same drive code runs with the same
numbers on the sim as on the boat. Only the correction keys move (PAIRED, and the controller entries the vessel
names); a key the vessel lacks is removed, so its default applies as on the vessel. Wiring (channel_map,
reversed, pwm pins) and the sim's own controller gains stay. The vessel's file is never written; the sim's is
backed up beside itself before a change (``.bak-crane-STAMP``), as astro apply does.
"""

import datetime
import os
from pathlib import Path

from crane import paths

PAIRED = ('characterization', 'decoupling', 'decoupling_negative', 'reverse_thrust_ratio')
DEFAULT_STATE = '~/.config/mhseals/hardware_sim.yaml'
MARK = '# crane sim: correction keys from '


class StateError(ValueError):
    pass


def target():
    """The sim's state file: ASTRO_STATE as exported (astro's sim profile), else astro's sim default."""
    return Path(os.path.expanduser(os.environ.get('ASTRO_STATE') or DEFAULT_STATE))


def source(value):
    p = Path(os.path.expanduser(str(value)))
    return p if p.is_absolute() else paths.ROOT / p


def merged(sim, vessel):
    """The sim state with the vessel's correction keys (a new dict)."""
    out = dict(sim or {})
    for key in PAIRED:
        if key in vessel:
            out[key] = vessel[key]
        else:
            out.pop(key, None)
    if isinstance(vessel.get('controller'), dict):
        out['controller'] = {**dict(out.get('controller') or {}), **vessel['controller']}
    return out


def apply(value, dest=None, now=None):
    """Copy VALUE's correction keys into the sim state file DEST (default target()); (path, changed, backup)."""
    import yaml
    src, dest = source(value), Path(dest) if dest else target()
    try:
        vessel = yaml.safe_load(src.read_text()) or {}
    except OSError as error:
        raise StateError(f'vessel_state {value}: {error.strerror}') from None
    if not isinstance(vessel, dict):
        raise StateError(f'vessel_state {value}: not a mapping')
    try:
        old_text = dest.read_text()
    except FileNotFoundError:
        old_text = ''
    sim = yaml.safe_load(old_text) or {} if old_text else {}
    new = merged(sim, vessel)
    if new == sim and old_text.startswith(MARK):
        return dest, False, None
    rel = str(src.relative_to(paths.ROOT)) if src.is_relative_to(paths.ROOT) else str(src)
    text = (f'{MARK}{rel} (crane sim up, vessel_state); the rest is this sim\'s own.\n'
            '# Written by astro apply: measured and tuned state. Undo: astro undo.\n'
            + yaml.safe_dump(new, sort_keys=False, default_flow_style=None, width=120))
    backup = None
    if old_text:
        stamp = (now or datetime.datetime.now()).strftime('%Y%m%d-%H%M%S')
        backup = dest.with_name(f'{dest.name}.bak-crane-{stamp}')
        backup.write_text(old_text)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + '.crane-tmp')
    tmp.write_text(text)
    tmp.replace(dest)
    return dest, True, backup
