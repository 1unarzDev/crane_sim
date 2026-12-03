"""The player's Vulkan pipeline cache kept across reboots.

Unity writes it to /tmp/<company>/<product>/vulkan_pso_cache.bin (its temporaryCachePath), and /tmp is cleared on
boot. Without that file every first boot after a reboot compiles each HDRP pipeline state again on first draw, which
costs most on weak GPUs. `sync` runs before a player starts and after it stops: it copies the newer copy across, so
the cache in ~/.cache/crane/pso survives reboots and the one in /tmp is ready before the player starts.
"""
import os
import shutil
import sys
from pathlib import Path

NAME = 'vulkan_pso_cache.bin'


def _identity(player):
    """(company, product) from the player's <Name>_Data/app.info, else None."""
    exe = Path(player)
    for data in exe.parent.glob('*_Data'):
        try:
            lines = (data / 'app.info').read_text().splitlines()
        except OSError:
            continue
        if len(lines) >= 2 and lines[0].strip() and lines[1].strip():
            return lines[0].strip(), lines[1].strip()
    return None


def paths(player, tmp='/tmp', keep=None):
    """(Unity's cache in TMP, the kept copy), or None when the player's identity is unknown or not on Linux."""
    ident = _identity(player)
    if ident is None or not sys.platform.startswith('linux'):
        return None
    company, product = ident
    keep = Path(keep) if keep else Path.home() / '.cache' / 'crane' / 'pso'
    return Path(tmp) / company / product / NAME, keep / f'{company}-{product}-{NAME}'


def sync(player, tmp='/tmp', keep=None):
    """Copy the newer non-empty cache over the other; returns 'kept', 'restored' or None. Never raises."""
    try:
        where = paths(player, tmp, keep)
        if where is None:
            return None
        live, kept = where

        def size_mtime(p):
            try:
                st = p.stat()
                return st.st_size, st.st_mtime
            except OSError:
                return 0, 0.0
        (ls, lm), (ks, km) = size_mtime(live), size_mtime(kept)
        if ls and (not ks or lm > km):
            kept.parent.mkdir(parents=True, exist_ok=True)
            tmp_copy = kept.with_suffix(f'.{os.getpid()}.tmp')
            shutil.copy2(live, tmp_copy)
            os.replace(tmp_copy, kept)
            return 'kept'
        if ks and not ls:
            live.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kept, live)
            return 'restored'
    except OSError:
        pass
    return None
