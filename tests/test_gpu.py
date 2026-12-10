from crane import gpu


def _card(root, name, vendor):
    d = root / name / 'device'
    d.mkdir(parents=True)
    (d / 'vendor').write_text(vendor + '\n')


def test_vendors_from_drm_cards_skip_connectors(tmp_path):
    _card(tmp_path, 'card0', '0x8086')
    _card(tmp_path, 'card1', '0x10de')
    _card(tmp_path, 'card0-HDMI-A-1', '0x1002')
    assert gpu.vendors(str(tmp_path)) == ['intel', 'nvidia']


def test_hybrid_laptop_with_only_nvidia_icd_lacks_intel():
    # tranquility on 12-10: Intel UHD + RTX 4050, only nvidia_icd.json installed
    assert gpu.missing(['intel', 'nvidia'], {'nvidia_icd.json'}, True) == ['intel']
    assert gpu.missing(['intel'], {'intel_icd.x86_64.json'}, True) == []
    assert gpu.missing(['intel'], {'intel_hasvk_icd.x86_64.json'}, True) == []
    assert gpu.missing(['amd'], {'radeon_icd.x86_64.json'}, True) == []
    assert gpu.missing(['amd'], {'amd_icd64.json'}, True) == []
    assert gpu.missing([], set(), False) == ['loader']


def test_install_command_per_distribution():
    assert gpu.install_command(['intel'], 'pacman', root=False)[0] == [
        'sudo', 'pacman', '-S', '--needed', '--noconfirm', 'vulkan-intel']
    argv, pkgs = gpu.install_command(['loader', 'intel', 'amd'], 'apt-get', root=True)
    assert argv[0] == 'apt-get' and pkgs == ['libvulkan1', 'mesa-vulkan-drivers']
    assert gpu.install_command(['intel'], 'zypper', root=True)[1] == ['libvulkan_intel']
    # NVIDIA's Vulkan driver is the vendor's own: nothing to install, only advice
    assert gpu.install_command(['nvidia'], 'pacman') == (None, [])
    assert any('NVIDIA' in line for line in gpu.advice(['nvidia'], 'pacman'))
    assert gpu.install_command(['intel'], 'none') == (None, [])


def test_advice_names_the_fix():
    lines = gpu.advice(['intel'], 'pacman')
    assert 'Intel' in lines[0] and lines[-1].endswith('vulkan-intel')
