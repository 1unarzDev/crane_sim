"""A sim's robot side runs with the corrections its plant was fitted beside.

A sim file's ``vessel_state: PATH`` (repo-relative) names a vessel's state file (e.g. the boat's hardware.yaml). On
up, its correction keys are copied into the sim's own state file, the one the stack names (its T2 ``state``:
``{env, default}``, the env the host tooling exports it in), so the same drive code runs with the same
numbers on the sim as on the boat. Only the correction keys move (PAIRED, and the controller entries the vessel
names); a key the vessel lacks is removed, so its default applies as on the vessel. Wiring (channel_map,
reversed, pwm pins) and the sim's own controller gains stay. The vessel's file is never written; the sim's is
backed up beside itself before a change (``.bak-crane-STAMP``), as astro apply does.

A plant card names what it was fitted with (its ``pairing``: decoupling, decoupling_negative, reverse_thrust_ratio,
channel_map; a card without one is uncharacterized: identity C, ratio 1, canonical outputs). ``pair`` makes the sim
state carry exactly that on every up: a sim with ``vessel_state: none`` takes the card's pairing, a sim with a vessel
takes the vessel's corrections and must match the card's pairing, else it is a startup error (a plant running
corrections it was not fitted with turns where the robot asks it to run straight).
"""

import datetime
import os
from pathlib import Path

from crane import paths

PAIRED = ('characterization', 'decoupling', 'decoupling_negative', 'reverse_thrust_ratio')
MARK = '# crane sim: correction keys from '


IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
CANONICAL = [1, 2, 3, 4]       # the sim's /thrusters/pwm index i drives the card's thruster i (FL, FR, RR, RL)
PAIRING = ('decoupling', 'decoupling_negative', 'reverse_thrust_ratio', 'channel_map')


class StateError(ValueError):
    pass


def card_pairing(card):
    """The card's pairing with every key concrete (decoupling_negative None: the same as decoupling)."""
    got = dict((card or {}).get('pairing') or {})
    unknown = set(got) - set(PAIRING) - {'source'}
    if unknown:
        raise StateError(f'card pairing has unknown keys {sorted(unknown)}; keys: {", ".join(PAIRING)}')
    return effective(got)


def effective(state):
    """The pairing keys of a state mapping as the drive applies them (its defaults where a key is absent)."""
    c = [float(v) for v in state.get('decoupling') or IDENTITY]
    n = state.get('decoupling_negative')
    return {'decoupling': c, 'decoupling_negative': [float(v) for v in n] if n else c,
            'reverse_thrust_ratio': float(state.get('reverse_thrust_ratio') or 1.0),
            'channel_map': [int(v) for v in state.get('channel_map') or CANONICAL]}


def mismatch(want, got):
    """'key: card X, state Y; ...' for each pairing key that differs (empty when they match)."""
    return '; '.join(f'{k}: card {want[k]}, state {got[k]}' for k in PAIRING
                     if (k == 'channel_map' and want[k] != got[k])
                     or (k != 'channel_map' and any(abs(a - b) > 1e-9 for a, b in
                                                    zip(_flat(want[k]), _flat(got[k])))))


def _flat(v):
    return v if isinstance(v, list) else [v]


def target(spec, instance=None):
    """The sim's state file the stack names (SPEC, its T2 ``state``): $env when exported, else default (instance
    N >= 1: its .iN file); None when the stack names none (its robot side keeps no state file)."""
    spec = spec if isinstance(spec, dict) else {'default': spec} if spec else {}
    if spec.get('env') and os.environ.get(spec['env']):
        return Path(os.path.expanduser(os.environ[spec['env']]))
    if not spec.get('default'):
        return None
    p = Path(os.path.expanduser(str(spec['default'])))
    return p.with_name(f'{p.stem}.i{instance}{p.suffix}') if instance else p


def source(value):
    p = Path(os.path.expanduser(str(value)))
    return p if p.is_absolute() else paths.ROOT / p


def merged(sim, vessel, keys=PAIRED):
    """The sim state with the vessel's correction keys (a new dict)."""
    out = dict(sim or {})
    for key in keys:
        if key in vessel:
            out[key] = vessel[key]
        else:
            out.pop(key, None)
    if isinstance(vessel.get('controller'), dict):
        out['controller'] = {**dict(out.get('controller') or {}), **vessel['controller']}
    return out


def pair(card, value, dest, now=None, card_name='the card'):
    """Pair the sim state file DEST with CARD (a profile dict): VALUE (a vessel state path) gives
    the corrections, which must match the card's pairing; None or 'none' writes the card's pairing. The sim's other
    keys stay. (path, changed, backup); StateError on a mismatch, before anything is written."""
    import yaml
    want = card_pairing(card)
    if value and str(value) != 'none':
        src = source(value)
        try:
            vessel = yaml.safe_load(src.read_text()) or {}
        except OSError as error:
            raise StateError(f'vessel_state {value}: {error.strerror}') from None
        if not isinstance(vessel, dict):
            raise StateError(f'vessel_state {value}: not a mapping')
        bad = mismatch(want, effective({**vessel, 'channel_map': want['channel_map']}))
        if bad:
            raise StateError(f'{card_name} was not fitted with vessel_state {value} ({bad}): use the card fitted '
                             'with that state, or --vessel-state none for the card\'s own pairing')
        rel = str(src.relative_to(paths.ROOT)) if src.is_relative_to(paths.ROOT) else str(src)
    else:
        vessel = {k: v for k, v in (card.get('pairing') or {}).items() if k in PAIRING and v is not None}
        rel = f'{card_name} (vessel_state none)'
        return _write(dest, {**vessel, 'channel_map': want['channel_map']}, rel, now, keys=PAIRING)
    return _write(dest, {**vessel, 'channel_map': want['channel_map']}, rel, now, keys=PAIRED + ('channel_map',))


def apply(value, dest, now=None):
    """Copy VALUE's correction keys into the sim state file DEST; (path, changed, backup)."""
    import yaml
    src = source(value)
    try:
        vessel = yaml.safe_load(src.read_text()) or {}
    except OSError as error:
        raise StateError(f'vessel_state {value}: {error.strerror}') from None
    if not isinstance(vessel, dict):
        raise StateError(f'vessel_state {value}: not a mapping')
    rel = str(src.relative_to(paths.ROOT)) if src.is_relative_to(paths.ROOT) else str(src)
    return _write(dest, vessel, rel, now)


def _write(dest, vessel, rel, now, keys=PAIRED):
    import yaml
    dest = Path(dest)
    try:
        old_text = dest.read_text()
    except FileNotFoundError:
        old_text = ''
    sim = yaml.safe_load(old_text) or {} if old_text else {}
    new = merged(sim, vessel, keys)
    if new == sim and old_text.startswith(MARK):
        return dest, False, None
    text = (f'{MARK}{rel} (crane sim up); the rest is this sim\'s own.\n'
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
