"""The Vulkan driver the T2 player needs, for every GPU in this computer.

The player renders through Vulkan only: a GPU whose vendor driver (its ICD) is not installed is one the player
cannot open, and it stops at start with a Vulkan error. An integrated Intel or AMD GPU gets its driver from Mesa,
which many distributions leave out of a desktop install (Arch's vulkan-intel, Debian's mesa-vulkan-drivers).
install.sh installs it (asking first, through sudo); crane doctor checks it.

    python -m crane.gpu              # what is missing and the command that installs it
    python -m crane.gpu --install [--yes]
"""
from __future__ import annotations

import argparse
import ctypes.util
import glob
import os
import shutil
import subprocess
import sys

VENDORS = {'0x8086': 'intel', '0x1002': 'amd', '0x10de': 'nvidia'}
NAMES = {'intel': 'Intel', 'amd': 'AMD', 'nvidia': 'NVIDIA'}
ICD_DIRS = ('/usr/share/vulkan/icd.d', '/etc/vulkan/icd.d', '/usr/local/share/vulkan/icd.d')
# ICD manifest names per vendor: Mesa's ANV (and HASVK for Intel before Gen 9), RADV or AMDVLK, NVIDIA's own.
ICDS = {'intel': ('intel_icd', 'intel_hasvk_icd'), 'amd': ('radeon_icd', 'amd_icd', 'amd_pro_icd'),
        'nvidia': ('nvidia_icd',)}
# manager: (install argv, the Vulkan loader, {vendor: the Mesa driver package}); NVIDIA's comes with its driver.
PACKAGES = {
    'pacman': (['pacman', '-S', '--needed', '--noconfirm'], 'vulkan-icd-loader',
               {'intel': 'vulkan-intel', 'amd': 'vulkan-radeon'}),
    'apt-get': (['apt-get', 'install', '-y'], 'libvulkan1',
                {'intel': 'mesa-vulkan-drivers', 'amd': 'mesa-vulkan-drivers'}),
    'dnf': (['dnf', 'install', '-y'], 'vulkan-loader',
            {'intel': 'mesa-vulkan-drivers', 'amd': 'mesa-vulkan-drivers'}),
    'zypper': (['zypper', '--non-interactive', 'install'], 'libvulkan1',
               {'intel': 'libvulkan_intel', 'amd': 'libvulkan_radeon'}),
}


def vendors(sysfs='/sys/class/drm'):
    """The GPU vendors in this computer (intel, amd, nvidia), from the kernel's DRM cards; in card order."""
    found = []
    for card in sorted(glob.glob(os.path.join(sysfs, 'card[0-9]*'))):
        if '-' in os.path.basename(card):          # a connector (card0-HDMI-A-1), not a GPU
            continue
        try:
            with open(os.path.join(card, 'device', 'vendor')) as f:
                vendor = VENDORS.get(f.read().strip().lower())
        except OSError:
            continue
        if vendor and vendor not in found:
            found.append(vendor)
    return found


def icds(dirs=ICD_DIRS):
    """The ICD manifest names installed (intel_icd.x86_64.json, ...)."""
    return {os.path.basename(p) for d in dirs for p in glob.glob(os.path.join(d, '*.json'))}


def has_loader():
    return bool(ctypes.util.find_library('vulkan')) or any(
        os.path.exists(os.path.join(d, 'libvulkan.so.1'))
        for d in ('/usr/lib', '/usr/lib64', '/usr/lib/x86_64-linux-gnu', '/usr/lib/aarch64-linux-gnu'))


def missing(found=None, installed=None, loader=None):
    """What the player lacks here: 'loader' (libvulkan) and every vendor in FOUND without its ICD."""
    found = vendors() if found is None else found
    installed = icds() if installed is None else installed
    loader = has_loader() if loader is None else loader
    out = [] if loader else ['loader']
    for vendor in found:
        if not any(name.startswith(prefix + '.') or name.startswith(prefix + '64') or name == prefix + '.json'
                   for name in installed for prefix in ICDS[vendor]):
            out.append(vendor)
    return out


def manager():
    return next((m for m in PACKAGES if shutil.which(m)), None)


def install_command(lacking, mgr=None, root=None):
    """(argv, packages) that installs the Mesa drivers and loader LACKING needs, else (None, []): no known
    package manager, or nothing it can install (NVIDIA's driver is the vendor's own)."""
    mgr = mgr if mgr is not None else manager()
    if mgr not in PACKAGES:
        return None, []
    argv, loader, drivers = PACKAGES[mgr]
    pkgs = [loader] if 'loader' in lacking else []
    for vendor in lacking:
        pkg = drivers.get(vendor)
        if pkg and pkg not in pkgs:
            pkgs.append(pkg)
    if not pkgs:
        return None, []
    root = (os.geteuid() == 0) if root is None else root
    return ([] if root else ['sudo']) + argv + pkgs, pkgs


def advice(lacking, mgr=None):
    """One line per missing piece: what fails, and the fix."""
    lines = []
    argv, _ = install_command(lacking, mgr)
    mesa = [NAMES[v] for v in lacking if v in ('intel', 'amd')]
    if 'loader' in lacking:
        lines.append('no Vulkan loader (libvulkan.so.1): the T2 player cannot start')
    if mesa:
        lines.append(f"no Vulkan driver for the {' and '.join(mesa)} GPU: the T2 player fails on it with a Vulkan error")
    if argv:
        lines.append('fix: ' + ' '.join(argv))
    elif mesa or 'loader' in lacking:
        lines.append("fix: install your distribution's Mesa Vulkan drivers and Vulkan loader")
    if 'nvidia' in lacking:
        lines.append("the NVIDIA GPU has no Vulkan driver: install NVIDIA's driver (its Vulkan driver comes with it)")
    return lines


def status():
    """(state, detail) for crane doctor."""
    if sys.platform == 'win32':
        dll = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'vulkan-1.dll')
        return ('ok', 'vulkan-1.dll present') if os.path.exists(dll) else (
            'missing', 'no vulkan-1.dll: install the current graphics driver from Intel, AMD or NVIDIA')
    if not sys.platform.startswith('linux'):
        return 'off', 'checked on Linux and Windows only'
    found = vendors()
    lacking = missing(found)
    if not lacking:
        return 'ok', f"Vulkan drivers for {', '.join(NAMES[v] for v in found) or 'no GPU found'}"
    return 'missing', '; '.join(advice(lacking))


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m crane.gpu', description=__doc__.split('\n\n')[0])
    p.add_argument('--install', action='store_true', help='install what is missing (sudo, asks first)')
    p.add_argument('--yes', action='store_true', help='with --install: do not ask')
    a = p.parse_args(argv)
    if not sys.platform.startswith('linux'):
        print(f'gpu: {status()[1]}')
        return 0
    found = vendors()
    lacking = missing(found)
    if not lacking:
        print(f"gpu: Vulkan drivers present for {', '.join(NAMES[v] for v in found) or 'no GPU found'}")
        return 0
    for line in advice(lacking):
        print(f'gpu: {line}')
    command, _ = install_command(lacking)
    if not (a.install and command):
        return 0
    if not a.yes:
        try:
            with open('/dev/tty') as tty:
                print(f"gpu: install now with: {' '.join(command)}? [Y/n] ", end='', flush=True)
                answer = tty.readline().strip().lower()
        except OSError:
            print('gpu: no terminal to ask on: run the command above yourself')
            return 0
        if answer not in ('', 'y', 'yes'):
            print('gpu: skipped; the T2 player needs it (crane doctor reminds you)')
            return 0
    print('+ ' + ' '.join(command), flush=True)
    rc = subprocess.call(command)
    if rc:
        print(f'gpu: the install failed ({rc}); run it yourself: ' + ' '.join(command))
    return 0


if __name__ == '__main__':
    sys.exit(main())
