"""from_state: a twin profile from a vessel's applied characterization reproduces what the vessel measured."""
import json
import os

import from_state as F
import plant as P

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "states", "blastoise-2026-11-27.yaml")
CROSS = {"surge": 0.0, "sway": 0.0}   # with the boat's own decoupling the twin runs straight


def _twin():
    return F.build(P.load_profile(P.IDEAL_PATH), F.load_state(STATE), CROSS)[0]


def test_the_twin_drifts_as_the_boat_did_with_its_corrections_on():
    got = F.measure_cross(_twin(), F.load_state(STATE))
    for axis, want in CROSS.items():
        assert abs(got[axis] - want) < 1e-3, (axis, got)


def test_the_twin_reaches_the_boats_speeds_where_the_boat_ran():
    rows = F.speed_table(_twin(), F.load_state(STATE), efforts=(0.5, 1.0))
    for d, e, v, want in rows:
        assert abs(v - want) <= 0.12 * want, (d, e, v, want)


def test_the_twin_runs_straight_without_corrections():
    state = dict(F.load_state(STATE), decoupling=None)
    prof = F.build(P.load_profile(P.IDEAL_PATH), F.load_state(STATE), None)[0]
    u, v, r = F.hold_rates(prof, state, [0.6, 0.0, 0.0])
    assert u > 0.5 and abs(r) < 1e-6 and abs(v) < 1e-6


def test_the_committed_twin_profile_is_what_the_state_builds():
    with open(os.path.join(HERE, "profiles", "blastoise-twin.json")) as f:
        committed = json.load(f)
    built = F.build(P.load_profile(P.IDEAL_PATH), F.load_state(STATE), CROSS,
                    "blastoise state 2026-11-27 (reconstructed); the plant carries what its decoupling cancels (no residual drift)")[0]
    assert json.loads(json.dumps(built)) == committed
