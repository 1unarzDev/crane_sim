"""crane/sim/vstate.py: a sim's robot side takes its vessel's corrections, and only those."""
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
