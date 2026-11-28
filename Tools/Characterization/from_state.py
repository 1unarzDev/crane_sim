"""A twin profile from a vessel's applied characterization: the numbers in its astro state file, not raw holds.

    python3 -I Tools/Characterization/from_state.py --state hardware.yaml --out profiles/blastoise-twin.json \
        [--cross surge=0.085 --cross sway=-0.017] [--base profiles/ideal.json] [--source TEXT]

The boat's corrections (decoupling, speed curves, limits) were fitted against the boat; a sim that runs the same
robot code with the same numbers must have a plant that shows the same behaviour, or the corrections fight a plant
they were never fitted on. This builds that plant from the very quantities the corrections came from:

  * D per signed axis = d * k_j (characterization.speed_curves, e|e| = d1 v + d2 v|v|; k_j from gate.axis_gains),
    so a pure-axis effort reaches the speed the boat reached, forward and reverse each;
  * added mass from characterization.t95, at the effort of the measured velocity limit (gate.fit_mu, no lags);
  * the envelope from characterization.motion_limits.velocity;
  * pairing: the state's decoupling, decoupling_negative and reverse_thrust_ratio and the sim's canonical outputs,
    the corrections the sim's robot side must run with this card (crane sim up refuses any other);
  * --cross AXIS=RATE: the yaw rate per unit AXIS effort that astro's watch test measured *with the state's
    decoupling in force* (procedures.cross_terms). It is fitted as a port/starboard and a bow/stern thrust
    imbalance (per-thruster kForward/kReverse scales, the same in Unity and in plant.ProfilePlant), with the
    robot's own thrust-domain mixer (mhseals_hardware thruster_mixer._mix) and the state's decoupling applied,
    so the twin drifts by exactly what the boat still drifted with its corrections on.

Mass, inertia, geometry and the thrust scale stay the base profile's: steady speeds fix only D/k, so the absolute
thrust is a gauge. Nothing here reads raw holds, so nothing goes through the gate; the provenance says so.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script dir
import gate as G  # noqa: E402
import plant as P  # noqa: E402

KIND = "twin"
ADDED_MASS_KEY = {"surge": "a11", "sway": "a22", "yaw": "a66"}
# canonical FL, FR, RR, RL: +1 on the port side / at the bow. A port/starboard imbalance turns a surge push, a
# bow/stern one a sway push.
PORT = (1.0, -1.0, -1.0, 1.0)
BOW = (1.0, 1.0, -1.0, -1.0)
CROSS_EFFORTS = (0.3, 0.45, 0.6)      # the watch test's pushes sit between its min effort 0.12 and the limits
SETTLE_S, MEASURE_S = 10.0, 4.0
# Where a fit left no linear term: the share of the drag at the velocity limit made linear, so the plant has some
# damping near rest (a pure v|v| law has none, and straight running is then only neutrally stable).
LINEAR_SHARE = {"surge": 0.3, "sway": 0.3, "yaw": 0.3}


# ---- the robot's mixer (mhseals_hardware thruster_mixer: mix_stages/_mix, unreversed, no channel map) ----------

MIXER = ((-1.0, 1.0, 1.0), (-1.0, -1.0, -1.0), (1.0, -1.0, 1.0), (1.0, 1.0, -1.0))


def _thrust_of(e, ratio):
    return e * abs(e) * (ratio if e < 0 else 1.0)


def _effort_of(f, ratio):
    return math.copysign(math.sqrt(abs(f) / (ratio if f < 0 else 1.0)), f)


def robot_mix(command, decoupling=None, decoupling_negative=None, reverse_ratio=1.0, mixer=MIXER):
    """Thruster efforts FL, FR, RR, RL for an effort command, as the driver computes them: clamp, decouple each
    axis alone (the C- columns for a negative axis), mix in thrust, desaturate together."""
    c = [max(-1.0, min(1.0, float(v))) for v in command]
    cp = decoupling or (1, 0, 0, 0, 1, 0, 0, 0, 1)
    cn = decoupling_negative or cp
    parts = []
    for j, v in enumerate(c):
        m = cn if v < 0 else cp
        parts.append([m[3 * r + j] * v for r in range(3)])
    per_axis = [[sum(g * part[k] for k, g in enumerate(row)) for part in parts] for row in mixer]
    thrust = [sum(_thrust_of(v, reverse_ratio) for v in row) for row in per_axis]
    raw = [_effort_of(f, reverse_ratio) for f in thrust]
    peak = max(1.0, *(abs(v) for v in raw))
    return [v / peak for v in raw]


# ---- the profile ---------------------------------------------------------------------------------------------

def load_state(path):
    import yaml
    with open(path) as f:
        return yaml.safe_load(f) or {}


def _scaled_thrusters(base, a, b):
    out = copy.deepcopy(base["thrusters"])
    order = {name: i for i, name in enumerate(G.MIXER_ROWS)}
    for t in out:
        i = order[t["name"]]
        s = 1.0 + a * PORT[i] + b * BOW[i]
        t["kForward"] = base_k(base, t["name"], "kForward") * s
        t["kReverse"] = base_k(base, t["name"], "kReverse") * s
    return out


def base_k(base, name, key):
    return next(t[key] for t in base["thrusters"] if t["name"] == name)


def build(base, state, cross=None, source=""):
    """(profile, notes): see the module docstring."""
    char = state.get("characterization") or {}
    curves = char.get("speed_curves") or {}
    missing = [d for d in G.DIRECTIONS if d not in curves]
    if missing:
        raise ValueError(f"state has no speed curve for {', '.join(missing)} (characterization.speed_curves)")
    hw = {"thruster_matrix": state.get("thruster_matrix")}
    cross = dict(cross or {})
    a = b = 0.0
    notes = []
    prof = copy.deepcopy(base)
    for _ in range(6):                    # D depends on k, the imbalance on D: a few fixed-point rounds
        prof["thrusters"] = _scaled_thrusters(base, a, b)
        _apply_curves(prof, base, char, curves, hw)
        if not cross:
            break
        got = measure_cross(prof, state)
        err = [got[k] - cross[k] for k in cross]
        if max(abs(e) for e in err) < 2e-4:
            break
        a, b = _newton(prof, base, char, curves, hw, state, cross, a, b)
    prof["name"] = "Twin"
    lines = [f"{d}: D1 {prof[d[:-1]]['d1' + ('Pos' if d.endswith('+') else 'Neg')]:.3f} "
             f"D2 {prof[d[:-1]]['d2' + ('Pos' if d.endswith('+') else 'Neg')]:.3f}" for d in G.DIRECTIONS]
    am = prof["addedMass"]
    notes += lines + [f"added mass: a11 {am['a11']:.1f} a22 {am['a22']:.1f} a66 {am['a66']:.2f} (a22 held at a11)",
                      f"imbalance: port {a:+.4f}, bow {b:+.4f}"]
    params = [{"name": n, "status": "provisional", "reason": "from the state file's applied characterization"}
              for n in ("surge", "sway", "yaw", "addedMass", "envelope")]
    params += [{"name": "thrusters", "status": "provisional" if cross else "prior",
                "reason": "imbalance fitted to the watch cross terms" if cross else "base thrust, no imbalance"},
               {"name": "mass", "status": "prior", "reason": "base (steady speeds fix only D/k)"},
               {"name": "izz", "status": "prior", "reason": "base"}]
    prof["provenance"] = {
        "kind": KIND,
        "source": source or "a vessel state file's characterization (Tools/Characterization/from_state.py)",
        "summary": "twin from applied characterization summaries (no raw holds, no gate)",
        "inputs": [], "gateReport": "", "parameters": params,
        "cross": {k: float(v) for k, v in cross.items()},
    }
    prof["pairing"] = pairing(state)
    P.validate_profile(prof)
    return prof, notes


def pairing(state):
    """What the twin is fitted with (crane/sim/vstate.py checks a sim's state against it on up): the state's
    corrections as the drive applies them, the sim's canonical outputs."""
    c = [float(v) for v in state.get("decoupling") or (1, 0, 0, 0, 1, 0, 0, 0, 1)]
    n = state.get("decoupling_negative")
    return {"decoupling": c, "decoupling_negative": [float(v) for v in n] if n else None,
            "reverse_thrust_ratio": float(state.get("reverse_thrust_ratio") or 1.0), "channel_map": [1, 2, 3, 4]}


def _apply_curves(prof, base, char, curves, hw):
    gains = G.axis_gains(prof, hw)
    limits = (char.get("motion_limits") or {}).get("velocity") or {}
    for d in G.DIRECTIONS:
        axis, suffix = d[:-1], "Pos" if d.endswith("+") else "Neg"
        k = gains[d]["k"]
        d1, d2 = float(curves[d].get("d1") or 0.0), float(curves[d].get("d2") or 0.0)
        vref = float(limits.get(axis) or 0.0)
        share = LINEAR_SHARE[axis]
        if d1 < 0.1 * share * d2 * vref and vref > 0:
            # a fit that pinned d1 at 0 leaves no damping near rest, and straight running is then unstable (the
            # Munk moment of a11 != a22 grows any yaw); keep the curve's value at the velocity limit, a share linear
            e2 = d1 * vref + d2 * vref * vref
            d1, d2 = share * e2 / vref, (1.0 - share) * e2 / (vref * vref)
        prof[axis]["d1" + suffix] = d1 * k
        prof[axis]["d2" + suffix] = d2 * k
    t95 = char.get("t95") or {}
    rigid_of = {"surge": base["mass"], "sway": base["mass"], "yaw": base["izz"]}
    for axis in G.AXES:
        vmax, c = limits.get(axis), curves[axis + "+"]
        if vmax:
            prof["envelope"][axis] = float(vmax)
        if vmax and t95.get(axis):
            e2 = G.curve_value(c, float(vmax))
            mu = G.fit_mu(float(t95[axis]), e2, c["d1"], c["d2"], (0.0, 0.0, 0.0), 1.0)
            meff = mu * gains[axis + "+"]["k"]
            if meff > rigid_of[axis]:
                prof["addedMass"][ADDED_MASS_KEY[axis]] = meff - rigid_of[axis]
    # The Munk moment (a22 - a11) u v turns any yaw into more yaw; a real hull's lift balances it, this plant has none,
    # so the sway added mass is held at the surge's (the sway t95 then comes out shorter than measured).
    am = prof["addedMass"]
    am["a22"] = min(am["a22"], am["a11"])


def _newton(prof, base, char, curves, hw, state, cross, a, b):
    keys = list(cross)

    def f(aa, bb):
        p = copy.deepcopy(prof)
        p["thrusters"] = _scaled_thrusters(base, aa, bb)
        _apply_curves(p, base, char, curves, hw)
        got = measure_cross(p, state)
        return [got[k] - cross[k] for k in keys]

    h = 1e-3
    f0 = f(a, b)
    fa, fb = f(a + h, b), f(a, b + h)
    J = [[(fa[i] - f0[i]) / h, (fb[i] - f0[i]) / h] for i in range(len(keys))]
    if len(keys) == 1:                     # one target: move the port imbalance alone
        return a - f0[0] / J[0][0], b
    det = J[0][0] * J[1][1] - J[0][1] * J[1][0]
    da = (f0[0] * J[1][1] - f0[1] * J[0][1]) / det
    db = (J[0][0] * f0[1] - J[1][0] * f0[0]) / det
    return max(-0.3, min(0.3, a - da)), max(-0.3, min(0.3, b - db))


def hold_rates(profile, state, command, settle_s=SETTLE_S, measure_s=MEASURE_S):
    """Mean body (u, v, r) over the last measure_s of an effort hold, through the robot's mixer with the state's
    decoupling, from rest in still water."""
    dt = profile["fixedDeltaTime"]
    pl = P.ProfilePlant(profile, dt)
    q = robot_mix(command, state.get("decoupling"), state.get("decoupling_negative"),
                  float(state.get("reverse_thrust_ratio") or 1.0))
    pwm = [1500.0 + 400.0 * v for v in q]
    n_settle, n_meas = int(settle_s / dt), int(measure_s / dt)
    acc = [0.0, 0.0, 0.0]
    for k in range(n_settle + n_meas):
        pl.step_pwm(pwm)
        if k >= n_settle:
            for i, x in enumerate(pl.body_velocity()):
                acc[i] += x
    return [x / n_meas for x in acc]


def measure_cross(profile, state, axes=("surge", "sway")):
    """{axis: yaw rate per unit effort}, the watch test's cross term: the slope of r over the pushes."""
    out = {}
    for axis in axes:
        j = G.AXES.index(axis)
        pts = []
        for e in CROSS_EFFORTS:
            cmd = [0.0, 0.0, 0.0]
            cmd[j] = e
            pts.append((e, hold_rates(profile, state, cmd)[2]))
        out[axis] = sum(e * r for e, r in pts) / sum(e * e for e, _ in pts)
    return out


def speed_table(profile, state, efforts=(0.25, 0.5, 1.0)):
    """[(direction, effort, twin speed, curve speed)]: the twin's steady pure-axis speeds against the state's
    speed curves (e|e| = d1 v + d2 v|v| solved for v)."""
    curves = (state.get("characterization") or {}).get("speed_curves") or {}
    rows = []
    for d in G.DIRECTIONS:
        j, s = G.parse_direction(d)
        for e in efforts:
            cmd = [0.0, 0.0, 0.0]
            cmd[j] = s * e
            v = hold_rates(profile, state, cmd, settle_s=25.0, measure_s=3.0)[j]
            c = curves[d]
            rows.append((d, e, abs(v), P.steady_speed(float(c.get("d1") or 0.0), float(c["d2"]), e * e)))
    return rows


def main(argv=None, log=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--state", required=True, help="the vessel's astro state file (hardware.yaml)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default=P.IDEAL_PATH)
    ap.add_argument("--cross", action="append", default=[], metavar="AXIS=RATE",
                    help="watch's yaw rate per unit AXIS effort (surge, sway), with the state's decoupling on")
    ap.add_argument("--source", default="")
    ap.add_argument("--check", action="store_true", help="print the twin's speeds against the curves")
    a = ap.parse_args(argv)
    cross = {}
    for item in a.cross:
        k, _, v = item.partition("=")
        if k not in ("surge", "sway"):
            ap.error(f"--cross {item}: AXIS is surge or sway")
        cross[k] = float(v)
    state = load_state(a.state)
    prof, notes = build(P.load_profile(a.base), state, cross, a.source)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(prof, f, indent=4, allow_nan=False)
        f.write("\n")
    for line in notes:
        log("  " + line)
    if cross:
        got = measure_cross(prof, state)
        log("  cross: " + ", ".join(f"{k} {got[k]:+.4f} rad/s per effort (want {cross[k]:+.4f})" for k in cross))
    if a.check:
        for d, e, v, want in speed_table(prof, state):
            log(f"  {d:6s} effort {e:.2f}: twin {v:.3f}  boat {want:.3f}")
    log(f"twin profile {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
