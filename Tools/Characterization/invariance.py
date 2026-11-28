"""Invariance of a sim pairing: a plant card stepped through the robot's own drive path (T1's path).

    python3 -I Tools/Characterization/invariance.py --state ~/.config/mhseals/hardware_sim.yaml \
        [--card profiles/ideal.json ...] [--current X,Y] [--dock ~/astro_dock] [--network-env FILE]

The drive's config comes from mhseals_hardware's own loader (defaults < the vessel profile's thrusters: < the state
file, exactly what drive.launch.py reads), its pulses from thruster_mixer.mix_stages, and the pulses step
plant.ProfilePlant as /thrusters/pwm does in crane/sim/t1node.py (message index i drives card thruster i). A plant
that the pairing fits runs these programs without drift:

  zero      no command: stays put
  surge+/-  pure surge, each sign: no yaw rate, no sway
  sway+     pure sway: no yaw rate
  yaw+      pure yaw: no translation of the CG
  diagonal  surge + sway: no yaw rate, no heading change

Numbers per program: steady body (u, v, r) over the last few seconds, the heading change and the offset from the
commanded line at the end. Needs astro_dock (ASTRO_DOCK, default ~/astro_dock) for the drive's code.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I drops the script dir
import plant as P  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = {          # name: (surge, sway, yaw) effort
    "zero": (0.0, 0.0, 0.0),
    "surge+": (0.6, 0.0, 0.0),
    "surge-": (-0.6, 0.0, 0.0),
    "sway+": (0.0, 0.6, 0.0),
    "yaw+": (0.0, 0.0, 0.5),
    "diagonal": (0.4, 0.4, 0.0),
}
SECONDS, TAIL_S = 30.0, 5.0
# Tolerances: what a straight-running pairing stays inside over SECONDS.
TOL = {"r": 0.01, "v": 0.02, "heading_deg": 5.0, "offset": 0.5, "zero": 0.01, "yaw_drift": 0.1}


def dock():
    return os.path.expanduser(os.environ.get("ASTRO_DOCK") or "~/astro_dock")


def hardware(dock_dir=None):
    """mhseals_hardware's (configuration, thruster_mixer) from astro_dock's source (ROS-free modules)."""
    src = os.path.join(dock_dir or dock(), "src", "mhseals_hardware")
    if not os.path.isfile(os.path.join(src, "mhseals_hardware", "thruster_mixer.py")):
        raise FileNotFoundError(f"no mhseals_hardware under {src} (set ASTRO_DOCK)")
    if src not in sys.path:
        sys.path.insert(0, src)
    return (importlib.import_module("mhseals_hardware.configuration"),
            importlib.import_module("mhseals_hardware.thruster_mixer"))


@contextlib.contextmanager
def _env(**values):
    old = {k: os.environ.get(k) for k in values}
    os.environ.update({k: v for k, v in values.items() if v is not None})
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def drive_config(state, network_env=None, dock_dir=None):
    """The drive's config for state file STATE as drive.launch.py loads it (NETWORK_ENV names the vessel profile,
    default astro_dock's profiles/sim)."""
    configuration, _ = hardware(dock_dir)
    env = network_env or os.path.join(dock_dir or dock(), "profiles", "sim", "network.env")
    with _env(ASTRO_NETWORK_ENV=env):
        return configuration.load_config(os.path.expanduser(str(state)))


class Drive:
    """Effort command -> /thrusters/pwm pulses, through mix_stages with the drive's config."""

    def __init__(self, cfg, dock_dir=None):
        _, mixer = hardware(dock_dir)
        self.mixer, self.cfg = mixer, cfg
        self.args = dict(
            mixer=mixer.validate_mixer(cfg["thruster_matrix"]),
            channel_map=mixer.validate_channel_map(cfg["channel_map"]),
            reversed=mixer.validate_reversed(cfg["reversed"]),
            decoupling=mixer.validate_decoupling(cfg["decoupling"]),
            decoupling_negative=mixer.validate_decoupling(cfg.get("decoupling_negative") or cfg["decoupling"]),
            reverse_ratio=mixer.validate_reverse_ratio(cfg["reverse_thrust_ratio"]))

    def pulses(self, command):
        return [float(p) for p in self.mixer.thruster_pulses(command, **self.args)]


def run(card, drive, command, seconds=SECONDS, current=(0.0, 0.0)):
    """Step CARD from rest at the origin under COMMAND held SECONDS; the program's numbers (see the module doc)."""
    dt = float(card["fixedDeltaTime"])
    pl = P.ProfilePlant(card, dt, current)
    pwm = drive.pulses(command)
    n, tail = int(round(seconds / dt)), int(round(TAIL_S / dt))
    acc = [0.0, 0.0, 0.0]
    for k in range(n):
        pl.step_pwm(pwm)
        if k >= n - tail:
            for i, x in enumerate(pl.body_velocity()):
                acc[i] += x / tail
    x, y, psi = pl.state[:3]
    u, v, r = acc
    sx, sy = command[0], command[1]
    norm = math.hypot(sx, sy)
    # the offset from the commanded line through the start (the body frame at rest is the world frame)
    offset = abs(-sy / norm * x + sx / norm * y) if norm > 0 else math.hypot(x, y)
    return {"u": u, "v": v, "r": r, "heading_deg": math.degrees(psi), "offset": offset, "dist": math.hypot(x, y)}


def verdict(name, m):
    """(ok, why) for program NAME's numbers M."""
    if name == "zero":
        bad = m["dist"] > TOL["zero"] or abs(m["heading_deg"]) > 0.1
        return not bad, f"moved {m['dist']:.3f} m, turned {m['heading_deg']:.2f} deg" if bad else ""
    if name == "yaw+":
        bad = m["dist"] > TOL["yaw_drift"]
        return not bad, f"CG moved {m['dist']:.2f} m" if bad else ""
    why = []
    if abs(m["r"]) > TOL["r"]:
        why.append(f"r {m['r']:+.3f} rad/s")
    if name.startswith("surge") and abs(m["v"]) > TOL["v"]:
        why.append(f"v {m['v']:+.3f} m/s")
    if abs(m["heading_deg"]) > TOL["heading_deg"]:
        why.append(f"turned {m['heading_deg']:+.0f} deg")
    if name != "diagonal" and m["offset"] > TOL["offset"]:   # a diagonal's track follows the axes' speeds
        why.append(f"{m['offset']:.1f} m off line")
    return not why, ", ".join(why)


def table(card, drive, current=(0.0, 0.0), programs=PROGRAMS):
    """{program: (numbers, ok, why)}."""
    out = {}
    for name, cmd in programs.items():
        m = run(card, drive, cmd, current=current)
        out[name] = (m, *verdict(name, m))
    return out


def card_path(name):
    p = os.path.expanduser(name)
    if os.path.isfile(p):
        return p
    return os.path.join(HERE, "profiles", name if name.endswith(".json") else name + ".json")


def main(argv=None, log=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--state", required=True, help="the sim's astro state file (the drive's operator YAML)")
    ap.add_argument("--card", action="append", help="plant card name or path (default: every card in profiles/)")
    ap.add_argument("--current", default="0,0", help="water current X,Y (m/s, world)")
    ap.add_argument("--network-env", help="the vessel profile's network.env (default astro_dock profiles/sim)")
    a = ap.parse_args(argv)
    cards = a.card or sorted(f[:-5] for f in os.listdir(os.path.join(HERE, "profiles"))
                             if f.endswith(".json") and not f.endswith(".gate.json"))
    current = tuple(float(v) for v in a.current.split(","))
    cfg = drive_config(a.state, a.network_env)
    drive = Drive(cfg)
    log(f"state {a.state}: C {cfg['decoupling']}, C- {cfg['decoupling_negative']}, "
        f"reverse {cfg['reverse_thrust_ratio']}, channel_map {cfg['channel_map']}, current {current}")
    failed = 0
    for name in cards:
        for prog, (m, ok, why) in table(P.load_profile(card_path(name)), drive, current).items():
            failed += not ok
            log(f"  {name:16s} {prog:9s} u {m['u']:+.3f} v {m['v']:+.3f} r {m['r']:+.3f} "
                f"psi {m['heading_deg']:+7.1f} off {m['offset']:6.2f}  {'ok' if ok else 'FAIL ' + why}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
