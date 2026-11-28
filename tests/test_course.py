"""Course configs (config/courses/*.yaml, crane/course.py): one file sets how a family's courses are generated and
how every tier gets them.

- the shipped roboboat_2026.yaml reproduces, seed for seed, the courses the generator made when the ranges were C#
  defaults (tests/fixtures/roboboat_2026_truth_sha256.json, 90 truths over four modes and a pinned case);
- the config's sha256 is part of each course's identity, and a changed range changes the course;
- crane course gen writes the same file into every tier that reads files; the tier configs read those folders
  and the 3-D player gets the same config and seed.
"""

import json
import shutil
from pathlib import Path

import pytest

from crane import cli, course, miniyaml, paths, player

ROOT = paths.ROOT
FAMILY = 'roboboat_2026'
FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / f'{FAMILY}_truth_sha256.json').read_text())
needs_coursegen = pytest.mark.skipif(not course.available(), reason='coursegen needs dotnet and the Unity editor')


def _shas(folder):
    return {int(f.stem.rsplit('-s', 1)[1]): json.loads(f.read_text()) for f in Path(folder).glob('*.json')}


def test_every_tier_reads_what_the_config_names():
    cfg = course.Config(FAMILY)
    boat = player.load_domain('boat')
    t1 = boat['tiers']['T1']['sim']['course']
    assert (ROOT / t1['dir']).resolve() == cfg.out('T1')           # the T1 live sim's committed fallback
    for tier in ('T0', 'T1'):                                       # the batch runs' scenario folders
        fast = miniyaml.safe_load((ROOT / boat['tiers'][tier]['config']).read_text())
        assert (ROOT / boat['tiers'][tier]['config']).parent / fast['scenarios']['dir'] == cfg.out(tier)
    assert cfg.out('theater') is not None and cfg.out('T2') is None
    args = player.env_args(boat, f'course:{FAMILY}', 4)
    assert args[args.index('--crane-course-config') + 1] == str(cfg.path) and args[-1] == '4'
    assert course.Config('pool').pool() == (10.0, 4.5, 1.5)
    with pytest.raises(course.CourseError):
        cfg.pool()


def test_constraint_toggles_and_limits_apply_as_the_generator_applies_them():
    spec = {'rows': [{'id': 'a', 'limit': {'min': 1}}, {'id': 'b', 'limit': {'max': 2}}]}
    assert course.apply_constraints(spec, {'constraints': {'off': [], 'limits': {}}}) is spec
    out = course.apply_constraints(spec, {'constraints': {'off': ['a'], 'limits': {'b': {'max': 3}}}})
    assert out['rows'] == [{'id': 'b', 'limit': {'max': 3}}]
    with pytest.raises(course.CourseError):
        course.apply_constraints(spec, {'constraints': {'off': ['z']}})


@needs_coursegen
def test_the_shipped_config_gives_every_seed_the_course_it_had_before(tmp_path):
    cfg = course.Config(FAMILY)
    for mode, want in FIXTURE['truths'].items():
        seeds = sorted(int(s) for s in want)
        course.generate(cfg, seeds, tmp_path / mode, mode=None if mode == 'pinned' else mode,
                        sets=FIXTURE['pinned'] if mode == 'pinned' else ())
        got = _shas(tmp_path / mode)
        assert {str(s): t['generator']['truth_sha256'] for s, t in got.items()} == want, mode
        for t in got.values():
            assert t['generator']['identity']['options']['config_sha256'] == cfg.sha256


@needs_coursegen
def test_a_changed_range_changes_the_course_and_a_bad_one_is_refused(tmp_path):
    text = course.Config(FAMILY).path.read_text()
    edited = tmp_path / f'{FAMILY}.yaml'
    edited.write_text(text.replace('channel_gates: {int: [4, 7]', 'channel_gates: {int: [5, 5]'))
    course.generate(edited, [3], tmp_path / 'out')
    t = _shas(tmp_path / 'out')[3]
    assert t['generator']['identity']['options']['config_sha256'] == course.Config(edited).sha256
    assert sum(g['task'] == 'debris_clearance' for g in t['gates']) == 5
    assert t['generator']['truth_sha256'] != FIXTURE['truths']['iid']['3']
    edited.write_text(text.replace('      channel_blacks: {int: [0, 2], tag: D}\n', ''))
    with pytest.raises(RuntimeError, match='channel_blacks: missing'):
        course.generate(edited, [3], tmp_path / 'bad')
    edited.write_text(text.replace('type: marina', 'type: lighthouse'))
    with pytest.raises(RuntimeError, match="task type 'lighthouse'"):
        course.generate(edited, [3], tmp_path / 'bad')


@needs_coursegen
def test_course_gen_writes_the_same_course_for_every_tier(tmp_path, capsys):
    text = course.Config(FAMILY).path.read_text()
    tiers = text[text.index('\ntiers:'):]
    cfg = tmp_path / f'{FAMILY}.yaml'
    cfg.write_text(text.replace(tiers, f'\ntiers:\n  T0: {{consume: truth, out: {tmp_path / "t0"}}}\n'
                                       f'  T1: {{consume: truth, out: {tmp_path / "t1"}}}\n'
                                       f'  T2: {{consume: generate}}\n'
                                       f'  theater: {{consume: replay, out: {tmp_path / "theater"}}}\n'))
    assert cli.main(['course', 'gen', str(cfg), '--seeds', '1,2', '--json']) == 0
    doc = json.loads(capsys.readouterr().out)
    files = {tier: {f.name: f.read_bytes() for f in (tmp_path / tier).glob('*.json')} for tier in ('t0', 't1', 'theater')}
    assert files['t0'] == files['t1'] == files['theater'] and len(files['t0']) == 2
    assert doc['truths'] == {'1': FIXTURE['truths']['iid']['1'], '2': FIXTURE['truths']['iid']['2']}
    assert doc['tiers']['T2']['player_args'][:2] == ['--crane-course-config', str(cfg)]
    assert shutil.which('dotnet')
