"""crane/sim/vstate.py: a sim's robot side takes its vessel's corrections, and only those."""
import importlib
import sys

import pytest
import yaml

from crane.sim import recipe, vstate

BOAT = {'channel_map': [1, 3, 2, 4], 'decoupling': [1, 0, 0, 0, 1, 0, 0.008, 0, 1],
        'characterization': {'speed_curves': {'surge+': {'d1': 0.03, 'd2': 0.36}}}, 'controller': {'drift_limit': 0.2}}
SIM = {'reverse_thrust_ratio': 0.78, 'channel_map': [1, 2, 3, 4], 'decoupling_negative': [1, 0, 0, 0, 1, 0, 0, 0, 1],
       'characterization': {'source': 'sim holds'}, 'controller': {'kp': [0.8, 0.8, 0.1]}}


def test_vessel_state_moves_the_corrections_keeps_the_wiring_and_gains_and_backs_up(tmp_path):
    boat, dest = tmp_path / 'boat.yaml', tmp_path / 'hardware_sim.yaml'
    boat.write_text(yaml.safe_dump(BOAT))
    dest.write_text(yaml.safe_dump(SIM))
    path, changed, backup = vstate.apply(str(boat), dest)
    got = yaml.safe_load(dest.read_text())
    assert changed and path == dest and yaml.safe_load(backup.read_text()) == SIM
    assert got['decoupling'] == BOAT['decoupling'] and got['characterization'] == BOAT['characterization']
    assert 'reverse_thrust_ratio' not in got and 'decoupling_negative' not in got   # the boat's defaults apply
    assert got['channel_map'] == [1, 2, 3, 4]                                        # the sim's own outputs
    assert got['controller'] == {'kp': [0.8, 0.8, 0.1], 'drift_limit': 0.2}
    assert dest.read_text().startswith(vstate.MARK)
    assert vstate.apply(str(boat), dest)[1:] == (False, None)                        # a second up changes nothing
    assert yaml.safe_load(boat.read_text()) == BOAT                                  # the vessel's file is read only


def test_vessel_state_writes_a_missing_sim_state(tmp_path):
    boat, dest = tmp_path / 'boat.yaml', tmp_path / 'new' / 'hardware_sim.yaml'
    boat.write_text(yaml.safe_dump(BOAT))
    assert vstate.apply(str(boat), dest)[1:] == (True, None)
    assert yaml.safe_load(dest.read_text())['decoupling'] == BOAT['decoupling']


def test_boat_sims_pair_the_twin_card_with_the_boats_state_and_the_ideal_sim_opts_out(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('CRANE_SIM', raising=False)
    monkeypatch.setenv('CRANE_CONFIG', str(tmp_path / 'crane.yaml'))
    for name in (None, 'roboboat', 'roboboat-high', 'roboboat-twin'):
        v = recipe.resolve(name).values
        assert v['card'] == 'blastoise-twin' and v['vessel_state'].endswith('blastoise-2026-11-27.yaml'), name
        assert vstate.source(v['vessel_state']).is_file()
    ideal = recipe.resolve('roboboat-ideal').values
    assert ideal['card'] == 'ideal' and ideal['vessel_state'] == 'none'
    assert recipe.resolve(None).values['current'] == '0'                             # still water unless asked


CARDS = vstate.paths.ROOT / 'Tools' / 'Characterization' / 'profiles'
STALE = {'reverse_thrust_ratio': 0.78, 'channel_map': [1, 3, 2, 4], 'decoupling': [1, 0, 0, 0, 1, 0, 0.008, 0, 1],
         'decoupling_negative': [1, 0, 0, 0.0004, 1, 0, -0.0017, 0, 1], 'characterization': {'source': 'sim holds'},
         'controller': {'kp': [0.8, 0.8, 0.1]}}


def _card(name):
    import json
    return json.loads((CARDS / f'{name}.json').read_text())


def test_every_committed_card_names_what_it_was_fitted_with():
    for path in CARDS.glob('*.json'):
        if not path.name.endswith('.gate.json'):
            assert set(_card(path.stem)['pairing']) >= set(vstate.PAIRING), path.name


def test_a_card_without_a_vessel_overwrites_a_leftover_pairing_and_keeps_the_sims_own_keys(tmp_path):
    dest = tmp_path / 'hardware_sim.yaml'
    dest.write_text(yaml.safe_dump(STALE))
    assert vstate.pair(_card('ideal'), 'none', dest)[1]
    got = yaml.safe_load(dest.read_text())
    assert vstate.effective(got) == vstate.card_pairing(_card('ideal'))
    assert got['decoupling'] == vstate.IDENTITY and 'decoupling_negative' not in got
    assert got['reverse_thrust_ratio'] == 1.0 and got['channel_map'] == [1, 2, 3, 4]
    assert got['characterization'] == STALE['characterization'] and got['controller'] == STALE['controller']
    assert vstate.pair(_card('ideal'), None, dest)[1:] == (False, None)          # a second up changes nothing


def test_the_twin_pairs_with_its_vessel_and_any_other_card_with_it_is_a_startup_error(tmp_path):
    boat = 'Tools/Characterization/states/blastoise-2026-11-27.yaml'
    dest = tmp_path / 'hardware_sim.yaml'
    dest.write_text(yaml.safe_dump(STALE))
    vstate.pair(_card('blastoise-twin'), boat, dest)
    assert vstate.effective(yaml.safe_load(dest.read_text())) == vstate.card_pairing(_card('blastoise-twin'))
    before = dest.read_text()
    for name in ('ideal', 'characterized'):
        try:
            vstate.pair(_card(name), boat, dest, card_name=name)
        except vstate.StateError as error:
            assert 'decoupling' in str(error) and '--vessel-state none' in str(error)
        else:
            raise AssertionError(f'{name} paired with the boat state')
    assert dest.read_text() == before                                            # refused before writing


def test_the_stack_names_the_state_file_and_an_instance_pairs_its_own(monkeypatch):
    spec = {'env': 'TEAM_STATE', 'default': '~/.config/team/state_sim.yaml'}
    monkeypatch.delenv('TEAM_STATE', raising=False)
    assert vstate.target(spec, 3).name == 'state_sim.i3.yaml' and vstate.target(spec, None).name == 'state_sim.yaml'
    monkeypatch.setenv('TEAM_STATE', '/x/exported.yaml')
    assert vstate.target(spec, 3) == vstate.Path('/x/exported.yaml')             # the host tooling's export wins
    assert vstate.target(None, 3) is None                                         # a stack without one pairs nothing


def _invariance():
    """Tools/Characterization/invariance.py (it needs astro_dock's mhseals_hardware: skipped without it)."""
    if str(CARDS.parent) not in sys.path:
        sys.path.insert(0, str(CARDS.parent))
    mod = importlib.import_module('invariance')
    try:
        mod.hardware()
    except FileNotFoundError as error:
        pytest.skip(str(error))
    return mod


def _paired_drive(inv, name, tmp_path, vessel=None):
    dest = tmp_path / f'{name}.yaml'
    vstate.pair(_card(name), vessel, dest)
    return inv.Drive(inv.drive_config(dest))


def test_a_card_paired_by_up_runs_straight_through_the_robots_drive(tmp_path):
    """The pairing up writes, through the drive's own config loader and mix_stages, on the card's plant (T1's path):
    no drift at zero, no turn or sway on pure surge either way, no translation on pure yaw, no turn on a diagonal."""
    inv = _invariance()
    for name in ('ideal', 'characterized', 'fixture-survey'):
        drive = _paired_drive(inv, name, tmp_path)
        for prog, (m, ok, why) in inv.table(_card(name), drive).items():
            assert ok, (name, prog, why)


def test_the_twin_paired_with_its_vessel_holds_its_rates(tmp_path):
    """The twin carries what the boat's C cancels; the cancellation is exact only in the fitted slope, so a 0.6 surge
    keeps a residual r of 0.007 rad/s (about 11 deg in 30 s open loop, the velocity loop's to hold)."""
    inv = _invariance()
    drive = _paired_drive(inv, 'blastoise-twin', tmp_path, 'Tools/Characterization/states/blastoise-2026-11-27.yaml')
    got = inv.table(_card('blastoise-twin'), drive)
    for prog in ('zero', 'sway+', 'yaw+', 'diagonal'):
        assert got[prog][1], (prog, got[prog][2])
    for prog in ('surge+', 'surge-'):
        m = got[prog][0]
        assert abs(m['r']) < inv.TOL['r'] and abs(m['v']) < inv.TOL['v'], (prog, m)


def test_a_card_on_corrections_it_was_not_fitted_with_spins(tmp_path):
    """Why up refuses a mismatch: Ideal on the twin's C (the leftover that vessel_state none used to keep) turns."""
    inv = _invariance()
    stale = tmp_path / 'stale.yaml'
    stale.write_text(yaml.safe_dump({'channel_map': [1, 2, 3, 4], 'decoupling': [1, 0, 0, 0, 1, 0, 0.008, 0, 1]}))
    m, ok, _ = inv.table(_card('ideal'), inv.Drive(inv.drive_config(stale)), programs={'s': (0.6, 0.0, 0.0)})['s']
    assert not ok and abs(m['heading_deg']) > 20
