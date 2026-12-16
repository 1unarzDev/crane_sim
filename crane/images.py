"""The Docker images `crane sim up` needs on this computer, fetched ahead of the first sim.

    crane images pull [--domain boat] [--dry-run]   # install.sh --release and crane update run this
    crane images status [--domain boat]             # which are here

Each image is the ROS side of a stack the sim can start here: the stack `auto` picks (a team's when its checkout
is on this computer) and crane's own bridge. A team's image comes from the team's registry (docker pull). The
bridge image is published beside each release as IMAGE:bridge-vX.Y.Z (IMAGE: config/release.yaml's image) and is
tagged here under the name config/stacks/bridge.yaml gives it; without a published one (a checkout ahead of a
release) it is built from docker/bridge. Never uses sudo.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

from crane import __version__, paths

DOCKER_GROUP_HINT = 'add yourself to the docker group (sudo usermod -aG docker $USER, then log in again)'


def release_image():
    """The image repository releases publish to: CRANE_IMAGE, else config/release.yaml's image."""
    if os.environ.get('CRANE_IMAGE'):
        return os.environ['CRANE_IMAGE']
    try:
        m = re.search(r'^image:\s*(\S+)', (paths.CONFIG / 'release.yaml').read_text(), re.M)
    except OSError:
        m = None
    return m.group(1) if m else 'lunarzdev/crane'


def published_bridge(version=__version__):
    return f'{release_image()}:bridge-v{version}'


def docker_state():
    """(ok, why): docker is installed and this user may use it."""
    if not shutil.which('docker'):
        return False, 'no docker on PATH: install Docker, then crane update (the ROS side of crane sim runs in it)'
    try:
        out = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], capture_output=True, text=True,
                             timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False, 'docker did not answer (is the Docker service running?)'
    if out.returncode != 0:
        err = (out.stderr or out.stdout).strip().splitlines()
        if any('permission denied' in line.lower() for line in err):
            return False, f'docker refuses this user: {DOCKER_GROUP_HINT}'
        return False, f'docker is not running ({err[-1] if err else "docker info failed"})'
    return True, out.stdout.strip()


def present(img):
    try:
        return subprocess.run(['docker', 'image', 'inspect', img], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def needed(domain='boat'):
    """[(image, build dir or None, stack name)] the sim's stacks on this computer use, the auto stack first."""
    from crane import player
    from crane.sim import config, stacks
    cfg = player.load_domain(domain)
    names = []
    try:
        name, _ = stacks.choose(cfg, 'auto')
        names.append(name)
    except stacks.StackError:
        pass
    if 'bridge' in stacks.allowed(cfg):
        names.append('bridge')
    out, seen = [], set()
    for name in dict.fromkeys(n for n in names if n and n != 'none'):
        t2 = (stacks.apply(cfg, name).get('tiers') or {}).get('T2') or {}
        spec = (t2.get('ros') or {}).get('image') or {}
        if not t2.get('ros') or not spec:
            continue
        try:
            img = config.image(t2)
        except Exception:                        # a team stack whose checkout or compose file is not readable
            continue
        if img not in seen:
            seen.add(img)
            out.append((img, spec.get('build'), name))
    return out


def _run(argv, dry, say, stream=None):
    say('+ ' + ' '.join(argv))
    if dry:
        return 0
    try:
        return subprocess.run(argv, stdout=stream).returncode
    except OSError as error:
        say(f'{argv[0]}: {error}')
        return 1


def fetch(img, build=None, dry=False, say=print, stream=None):
    """IMG on this computer: 'ok' (it was), 'pulled', 'built', or 'failed'. With BUILD (crane's own image), the
    release's published copy is pulled and tagged IMG, else it is built from BUILD."""
    if present(img):
        return 'ok'
    if build:
        src = published_bridge()
        say(f'{img}: pulling the release\'s copy {src}')
        if _run(['docker', 'pull', src], dry, say, stream) == 0 and _run(['docker', 'tag', src, img], dry, say, stream) == 0:
            return 'pulled'
        say(f'{img}: no published copy of {__version__}; building it from {paths.ROOT / build} (a few minutes)')
        return 'built' if _run(['docker', 'build', '-t', img, str(paths.ROOT / build)], dry, say, stream) == 0 else 'failed'
    say(f'{img}: pulling it (several GB the first time)')
    return 'pulled' if _run(['docker', 'pull', img], dry, say, stream) == 0 else 'failed'


def pull(domain='boat', dry=False, say=print):
    """Every image the sim needs here; 0 when all are present after it, 1 when one failed, 0 with a note when
    docker is missing (the installer goes on: crane doctor says what to do)."""
    ok, why = docker_state()
    if not ok:
        say(f'images: skipped: {why}')
        return 0
    try:
        want = needed(domain)
    except Exception as error:                   # a broken team stack file must not stop an install
        say(f'images: could not read the stacks ({error}); crane sim up names what is missing')
        return 0
    failed = 0
    for img, build, stack in want:
        got = fetch(img, build, dry, say)
        say(f'images: {img} ({stack} stack): {got}')
        failed += got == 'failed'
    return 1 if failed else 0


def status(domain='boat', say=print):
    ok, why = docker_state()
    if not ok:
        say(f'images: {why}')
        return 1
    missing = 0
    for img, _, stack in needed(domain):
        here = present(img)
        missing += not here
        say(f'{"ok" if here else "missing":8s} {img} ({stack} stack)')
    if missing:
        say('next: crane images pull')
    return 1 if missing else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='crane images', description='The Docker images crane sim up needs here: '
                                 'pull fetches the missing ones, status lists them.')
    ap.add_argument('action', choices=['pull', 'status'], nargs='?', default='status')
    ap.add_argument('--domain', default='boat')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    say = lambda line: print(line, flush=True)
    if a.action == 'pull':
        return pull(a.domain, a.dry_run, say)
    return status(a.domain, say)


if __name__ == '__main__':
    sys.exit(main())
