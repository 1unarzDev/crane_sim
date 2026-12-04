"""crane doctor's quality row: the Python mirror of CraneTierPolicy.StartTier and the saved choice."""
import json

from crane import doctor


def test_start_quality_mirrors_the_player_policy():
    assert doctor.start_quality('llvmpipe (LLVM 17.0.6, 256 bits)') == 'minimal'
    assert doctor.start_quality('Intel(R) UHD Graphics 620') == 'minimal'
    assert doctor.start_quality('Intel(R) Arc(TM) A770 Graphics', 16000) == 'full'
    assert doctor.start_quality('AMD Radeon Graphics (RADV REMBRANDT)') == 'minimal'
    assert doctor.start_quality('AMD Radeon RX 7900 XTX', 24000) == 'full'
    assert doctor.start_quality('NVIDIA GeForce GTX 1050', 2048) == 'minimal'
    assert doctor.start_quality('NVIDIA GeForce RTX 3060 Laptop GPU', 6144) == 'balanced'
    assert doctor.start_quality('NVIDIA GeForce RTX 4070 Ti SUPER', 16376) == 'full'
    assert doctor.start_quality('NVIDIA GeForce RTX 4070', 0) == 'full'      # unknown VRAM: the policy's default


def test_quality_row_prefers_the_saved_choice(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, 'graphics_devices', lambda: [('Intel(R) UHD Graphics 620', 'integrated')])
    monkeypatch.setattr(doctor, '_player_data', lambda: tmp_path)
    level, text = doctor._quality()
    assert level == 'ok' and text.startswith('minimal (auto; an integrated')
    (tmp_path / 'crane-sim-profile.json').write_text(json.dumps({'profile': 'balanced', 'source': 'manual'}))
    assert doctor._quality()[1].startswith('balanced (chosen)')


def test_quality_row_warns_without_a_gpu(monkeypatch):
    monkeypatch.setattr(doctor, 'graphics_devices', lambda: [])
    level, text = doctor._quality()
    assert level == 'warn' and 'T1' in text
