"""crane sim up|down|status|logs: the T2 world (the ROS side in its container, the player on heavy unity), or the
T1 world (the T1 node beside the launch in the same container, crane/sim/t1.py).

The state dir (config.run_dir, ~/.cache/sim_up) holds what down and status read: player.pid (the player's
process group), player.path, mode, tier, domain, port, seed, current, the logs and the course truth; for T1 also
odom, rate, t1.json, t1.log and t1.alive. down stops only that process group and the domain's own container, never
a tmux server or another container.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from crane import paths, player as resolver
from crane.sim import config, psocache, t1
from crane.sim.config import PROG, SimError


def _say(msg, stream=None):
    print(f'{config.invoked_as()}: {msg}', file=stream or sys.stdout, flush=True)


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ''


def alive(run):
    """The player's pid (its own process group) is alive."""
    pid = _read(run / 'player.pid')
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def ros_up(container):
    if not container:                          # the none stack: no ROS side
        return False
    try:
        out = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', container],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.returncode == 0 and out.stdout.strip() == 'true'


def listening(port):
    """A TCP socket listens on PORT (any address), from /proc/net/tcp{,6}; else `ss -ltn`."""
    found = False
    for name in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            lines = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        found = True
        for line in lines:
            f = line.split()
            if len(f) > 3 and f[3] == '0A' and int(f[1].rsplit(':', 1)[1], 16) == port:
                return True
    if found:
        return False
    try:
        out = subprocess.run(['ss', '-ltn', f'sport = :{port}'], capture_output=True, text=True, timeout=10)
        return 'LISTEN' in out.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _current_text(t2, value):
    default = str((t2.get('current') or {}).get('default') or '')
    ds, _, dt = default.partition(',')
    if value == 'default':
        return f'{ds} m/s toward {dt} deg (the scene default)'
    s, _, d = value.partition(',')
    return f'{s} m/s toward {d} deg (--current; the scene default is {ds} m/s toward {dt} deg)'


def state(cfg, t2, run):
    """What status reports, as a dict (status --json prints it)."""
    ros = t2.get('ros') or {}
    container = ros.get('container')
    is_t1 = t2.get('tier') == 'T1'
    beat = t1.heartbeat(run) if is_t1 else None
    player_up, ros_running = (beat is not None) if is_t1 else alive(run), ros_up(container)
    log = run / (t1.LOG if is_t1 else 'player.log')
    marker = t2.get('ready_marker') or ''
    try:
        ready = bool(marker) and marker in log.read_text(errors='replace')
    except OSError:
        ready = False
    current = _read(run / 'current')
    truth = (t2.get('truth') or {}).get('file') or 'course_truth.json'
    launch = (_read(run / 'ros.launch') or str(ros.get('launch'))).split(None, 1) if ros.get('launch') else \
        ['', str(ros.get('command') or '').split(' --', 1)[0]]
    extra = {}
    if is_t1:
        extra = {'tier': 'T1', 'odom': _read(run / 'odom') or t2.get('odom'), 'rate': _read(run / 'rate') or None,
                 'world_name': _read(run / 'world') or 'course',
                 'world': {'running': player_up, 't_sim': beat and beat.get('t_sim'), 'rate': beat and beat.get('rate'),
                           'heartbeat_age_s': beat and beat.get('age_s')}}
    n = config.instance()
    nxt = list((t2.get('next_up') if player_up or ros_running else t2.get('next_down')) or [])
    flag = f' --instance {n}' if n else ''
    if n and (player_up or ros_running) and _read(run / 'domain'):   # {instance}: the line names it itself
        nxt = [cmd if '{instance}' in cmd else f"ROS_DOMAIN_ID={_read(run / 'domain')} {cmd}" for cmd in nxt]
    nxt = [config.subst(cmd, instance=flag) for cmd in nxt]
    return {
        **extra,
        'instance': n, 'nav_args': read_nav(run) or None, 'instances': None if n else other_instances(t2),
        'schema': 'crane.sim.status/1', 'domain': cfg.get('name'), 'mode': _read(run / 'mode') or None,
        'robot': config.robot(t2), 'vessel': config.robot(t2),           # vessel: robot's old name, one release
        'ros_domain_id': _read(run / 'domain') or None, 'port': _read(run / 'port') or None,
        'player': {'running': player_up, 'pgid': _read(run / 'player.pid') if player_up else None,
                   'path': _read(run / 'player.path') or None},
        'ros': {'running': ros_running, 'container': container, 'launch': launch[1] if len(launch) > 1 else ''},
        'stack': _read(run / 'stack') or t2.get('stack') or None,
        'course': {'ready': ready, 'seed': _read(run / 'seed') or None, 'truth': str(run / truth)},
        'current': current or None, 'current_text': _current_text(t2, current) if current else None,
        'restarted': _read(run / 'restarted') or None,
        'logs': [str(run / n) for n in ((t1.LOG, 'ros.log') if is_t1 else ('player.log', 'player-stdout.log', 'ros.log'))],
        'errors': None if is_t1 else log_errors(log),
        'next': nxt,
    }


def other_instances(t2):
    """The running instances, one dict each (instance, tier, ros_domain_id, container); [] when none."""
    found = []
    name = t2['ros']['container']
    for i in config.instances():
        container, path = f'{name}_{i}', config.state_base() / str(i)
        if ros_up(container):
            found.append({'instance': i, 'tier': 'T1' if _read(path / 'tier') == 'T1' else 'T2',
                          'ros_domain_id': _read(path / 'domain') or None, 'container': container})
    return found


ERROR_LINE = re.compile(r'\b[A-Z]\w*Exception\b|^(?:Error|ERROR)\b')


def log_errors(path, top=1):
    """{'lines', 'kinds', 'top': [(count, text)]}: the error and exception lines of a player log, grouped with their
    numbers blanked (a release player never shows them on screen; status names them in one line)."""
    kinds = {}
    try:
        with open(path, errors='replace') as f:
            for line in f:
                if ERROR_LINE.search(line) and not line.startswith('ROS-TCP: '):   # expected retries
                    key = re.sub(r'\d+(\.\d+)?', 'N', line.strip())[:120]
                    kinds[key] = kinds.get(key, 0) + 1
    except OSError:
        return {'lines': 0, 'kinds': 0, 'top': []}
    ranked = sorted(((n, k) for k, n in kinds.items()), reverse=True)
    return {'lines': sum(kinds.values()), 'kinds': len(kinds), 'top': ranked[:top]}


def status_lines(s):
    """The status block, line for line as sim_up printed it."""
    lines = [f'{PROG} status', f"  mode:      {s['mode'] or '-'}"]
    if s.get('tier') == 'T1':
        lines += [f"  tier:      T1 (odom {s['odom']}, rate {t1.rate_text(s['rate'] or 1)})",
                  f"  vessel:    {s['vessel']}   ROS_DOMAIN_ID {s['ros_domain_id'] or '-'}   endpoint none (T1)"]
        w = s['world']
        pace = f"{w['rate']:g}x real time" if w['rate'] else 'starting'     # the first heartbeat has no rate yet
        name = '' if s.get('world_name', 'course') == 'course' else f"{s['world_name']}, "
        lines.append(f"  world:     {name}T1 node running, t {w['t_sim']:.1f} s sim, {pace}"
                     if w['running'] else f'  world:     {name}T1 node stopped')
    else:
        lines.append(f"  vessel:    {s['vessel']}   ROS_DOMAIN_ID {s['ros_domain_id'] or '-'}   endpoint 127.0.0.1:{s['port'] or '-'}")
        p = s['player']
        lines.append(f"  player:    running, pgid {p['pgid']} ({p['path'] or ''})" if p['running'] else '  player:    stopped')
    r = s['ros']
    lines.append(f"  ros:       container {r['container']} running ({r['launch']})" if r['running'] else '  ros:       stopped')
    if s.get('stack'):
        lines.append(f"  stack:     {s['stack']}")
    if s['course']['ready'] and s.get('world_name', 'course') != 'course':
        lines.append('  course:    none (pool)')
    elif s['course']['ready']:
        lines.append(f"  course:    ready (seed {s['course']['seed'] or ''}, truth {s['course']['truth']})")
    if s.get('nav_args'):
        lines.append('  nav args:  ' + ' '.join(f'{k}:={v}' for k, v in s['nav_args'].items()))
    if s['current_text']:
        lines.append(f"  current:   {s['current_text']}")
    if s.get('restarted'):
        lines.append(f"  restarted: {s['restarted']}")
    lines.append(f"  logs:      {'  '.join(s['logs'])}")
    e = s.get('errors') or {}
    if e.get('lines'):
        n, text = e['top'][0]
        lines.append(f"  errors:    {e['lines']} in player.log, {e['kinds']} kind{'s' if e['kinds'] > 1 else ''} "
                     f"(most: {text} x{n}); crane sim logs")
    if s.get('instance'):
        lines.insert(1, f"  instance:  {s['instance']}")
    for o in s.get('instances') or []:
        lines.append(f"  instance {o['instance']}: {o['tier']}, ROS_DOMAIN_ID {o['ros_domain_id'] or '-'}, "
                     f"container {o['container']} running")
    for i, cmd in enumerate(s['next']):
        lines.append(f"  {'next:' if i == 0 else '':10s} {cmd}")
    return lines


def status(cfg, t2, run, as_json=False):
    s = state(cfg, t2, run)
    if as_json:
        print(json.dumps(s, indent=2))
    else:
        print('\n'.join(status_lines(s)), flush=True)
    return 0


GRACE_S = 10     # down: how long the player's process group gets after TERM before KILL


def stop_group(pg, grace_s=GRACE_S):
    """TERM the process group, poll every 0.5 s for up to grace_s, then KILL it: 'gone', 'term' or 'kill'."""
    try:
        os.killpg(pg, signal.SIGTERM)
    except OSError:
        return 'gone'
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        time.sleep(0.5)
        try:
            os.killpg(pg, 0)
        except OSError:
            return 'term'
    try:
        os.killpg(pg, signal.SIGKILL)
    except OSError:
        return 'term'
    return 'kill'


def down(cfg, t2, run, as_json=False, stream=None):
    """Stop the player's process group (TERM, up to GRACE_S, then KILL) and the domain's container."""
    pg, stopped = _read(run / 'player.pid'), None
    if pg:
        try:
            stopped = stop_group(int(pg))
        except ValueError:
            pass
        (run / 'player.pid').unlink(missing_ok=True)
    if _read(run / 'player.path'):
        psocache.sync(_read(run / 'player.path'))  # keep what this player compiled beyond the next reboot
    container = (t2.get('ros') or {}).get('container')
    try:
        if container:
            subprocess.run(['docker', 'rm', '-f', container], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pass
    for n in ('domain', 'port', 'current', 'player.argv', 'ros.docker', 'restarted', 'tier', 'odom', 'rate', 'world',
              'nav.args', 'ros.launch', 'stack', t1.ALIVE):
        (run / n).unlink(missing_ok=True)
    if as_json:
        print(json.dumps({'schema': 'crane.sim.down/1', 'down': True, 'player': stopped, 'container': container, 'run': str(run)}))
    else:
        _say('down', stream)
    return 0


def in_container(path, container_home):
    """PATH with a leading $HOME as the container user's home (container_home), else unchanged."""
    host = str(config.home()).rstrip('/')
    if container_home and host and (path == host or path.startswith(host + '/')):
        return str(container_home).rstrip('/') + path[len(host):]
    return path


def base_launch(t2, port):
    """The stack's ros2 launch ARGS with the {port} filled (no nav arguments)."""
    return config.subst((t2.get('ros') or {}).get('launch') or '', port=port)


def docker_args(t2, run, d, port, img, nav=None):
    """The `docker run` argv of the ROS side: host network and IPC like the dev container, on domain d; nav
    {name: value} are the nav arguments for the first launch."""
    ros = t2.get('ros') or {}
    ws = ros.get('workspace') or '/workspace'
    values = {'ws': ws, 'run': run, 'dock': config.dock(t2) or '', 'home': config.home(), 'port': port,
              'ip': ros.get('ip') or '127.0.0.1', 'uid': os.getuid(), 'gid': os.getgid()}
    if ros.get('command'):                       # a stack that runs one command (crane's bridge), not a launch
        command = config.subst(ros['command'], **values)
        launch = command if command == 'wait' else 'exec ' + command    # wait: the T1 node in the background is all
    else:
        launch = f'exec ros2 launch {base_launch(t2, port)}{config.nav_words(nav, t2, run)}'
    is_t1 = t2.get('tier') == 'T1'
    if is_t1:                                    # the T1 node in the background, beside the launch
        launch = t1.command(t2, run) + launch
    a = ['docker', 'run', '-d', '--name', ros['container']]
    if ros.get('label'):
        a += ['--label', ros['label']]
    a += ['--init', '--network', 'host', '--ipc', 'host']
    if os.path.exists('/etc/localtime'):            # the host's clock zone: the stack's log times and day folders
        a += ['-v', '/etc/localtime:/etc/localtime:ro']
    if ros.get('user'):
        a += ['--user', config.subst(ros['user'], **values)]
    a += ['-e', f'ROS_DOMAIN_ID={d}']
    if config.instance():                        # the stack's shell (astro env) derives the domain from these:
        n = config.instance()                    # without them a parallel world's stack joins instance 0's domain
        a += ['-e', f'CRANE_SIM_INSTANCE={n}', '-e', f'ASTRO_SIM_INSTANCE={n}']
    for e in config.container_env(t2):           # loopback discovery, the sim robot's name; the stack's env may override
        a += ['-e', e]
    for e in ros.get('env') or []:
        a += ['-e', config.subst(e, **values)]
    for name in ros.get('state_env') or []:      # the exported state path, as seen in the container
        if os.environ.get(name):
            a += ['-e', f'{name}={in_container(os.environ[name], ros.get("home"))}']
    for m in ros.get('mounts') or []:
        a += ['-v', config.subst(m, **values)]
    for m in t1.mounts(t2) if is_t1 else ():
        a += ['-v', m]
    a += ['-w', ws, '--entrypoint', 'bash', img, '-c', f'{launch} >{run}/ros.log 2>&1']
    return a


def job_workers(cores=None):
    """Unity's job workers: about half the cores, 2 to 6. Unity's own default (one per core) spins them while
    they wait, a core or more of CPU for nothing on a sim that needs few."""
    return max(2, min(6, (cores or os.cpu_count() or 4) // 2))


def headless_quality():
    """The render tier a headless player is given, or None: its saved one (manual, or measured on this device)
    applies on its own. A batch player never measures (it takes full without a saved tier), so without one crane
    names the tier this device starts on, the player's own rule (doctor.start_quality): minimal on an integrated
    or software GPU."""
    from crane import doctor
    try:
        saved = json.loads((doctor._player_data() / 'crane-sim-profile.json').read_text())
    except (OSError, ValueError):
        saved = {}
    if saved.get('profile') in doctor.QUALITIES:
        return None
    devices = [d for d in doctor.graphics_devices() if d[1] != 'cpu'] or doctor.graphics_devices()
    if not devices:
        return None
    name, kind = next((d for d in devices if d[1] == 'discrete'), devices[0])
    if kind == 'cpu' or doctor.integrated_or_software(name):
        return doctor.start_quality(name)
    return doctor.start_quality(name, doctor._vram_mb())


def tuning(mode, args, quality=None):
    """The player args crane puts ahead of the resolved ones for MODE, unless ARGS name them already:
    - headless: -batchmode. Nobody watches a headless player, yet as a window (under xvfb) it drew the viewer and
      spun its Vulkan present thread every frame, about 3-4 cores on a 24-core laptop; a batch player renders the
      sensor cameras on demand and keeps HDRP's water updating (CraneRuntimeOptions), at a fifth of the CPU with
      the same camera, LiDAR, detection and clock rates. Its tier: headless_quality. CRANE_SIM_BATCH=0 turns it off.
    - always: -job-worker-count (job_workers)."""
    out = []
    batch = os.environ.get('CRANE_SIM_BATCH', '1') != '0'          # CRANE_SIM_BATCH=0: headless as a window again
    if mode == 'headless' and batch and '-batchmode' not in args and '--crane-evidence-overlay' not in args:
        out.append('-batchmode')                 # (the evidence overlay captures the window: it keeps one)
    if '-job-worker-count' not in args:
        out += ['-job-worker-count', str(job_workers())]
    if mode == 'headless' and '--crane-sim-profile' not in args:
        q = quality if quality is not None else headless_quality()
        if q:
            out += ['--crane-sim-profile', q]
    return out


TUNING = {'-batchmode': 0, '-job-worker-count': 1, '--crane-sim-profile': 1}   # flag: values after it


def untuned(args):
    """ARGS without the tuning crane put at their front (a saved launch's, before its display is swapped)."""
    args, i = list(args), 0
    while i < len(args) and args[i] in TUNING:
        i += 1 + TUNING[args[i]]
    return args[i:]


def launch_cmd(t2, guard, mode, player, args, quality=None):
    """guard + the display wrapper + the player + its tuning for MODE: what runs in the player's own process group.
    The player runs at normal priority: on a few-core machine a niced player lost its boot to the ROS stack starting
    beside it; the tuning (fewer job workers, batch mode headless) is what keeps it from loading the machine."""
    width, height = (t2.get('screen') or [1280, 720])[:2]
    view = ['env', 'SDL_VIDEODRIVER=x11']   # the owner's display (XWayland under Wayland)
    if mode == 'headless':                 # only xvfb's display: with WAYLAND_DISPLAY set, SDL would pick Wayland
        view = ['env', '-u', 'WAYLAND_DISPLAY', 'SDL_VIDEODRIVER=x11', 'xvfb-run', '-a', '-s',
                f'-screen 0 {width}x{height}x24']
    args = untuned(args)
    return [*guard, *view, player, *tuning(mode, args, quality), *args]


def _tail(path, n=20):
    try:
        lines = Path(path).read_text(errors='replace').splitlines()[-n:]
    except OSError:
        return
    if lines:
        print('\n'.join(lines), file=sys.stderr, flush=True)


def display_mode(given=None):
    """--display, else a window only for a person at a terminal with a display; agents and scripts: headless."""
    if given and given != 'auto':
        return given
    on_tty = sys.stdin is not None and sys.stdin.isatty()
    return 'window' if on_tty and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')) else 'headless'


def plan(cfg, t2, run, o, mode, current, as_json=False):
    """up --dry-run: the resolved player argv and the ROS side's docker run, and nothing starts. What cannot be
    resolved on this host (no player, no robot profile, no image) shows as <...> with its one-line reason."""
    import shlex
    ros = t2.get('ros') or {}
    problems = []

    def get(fn, *a, placeholder):
        try:
            return fn(*a)
        except SimError as error:
            problems.append(str(error))
            return placeholder
    guard = get(config.heavy, t2, placeholder=['<heavy>', 'unity'])
    player = get(config.find_player, t2, o.player, placeholder='<player>')
    d = get(config.domain_id, t2, placeholder=None)
    port = config.port_base(t2) + (d or 0)
    img = get(config.image, t2, placeholder='<image>')
    args = resolver.resolve(cfg, env=o.env, robot=o.robot, card=o.card, seed=o.seed, profile=o.profile,
                            current=current, sets=o.sets, ros={'ip': ros.get('ip'), 'port': port},
                            extra=o.extra, out=run)
    player_argv = launch_cmd(t2, guard, mode, player, args)
    docker = docker_args(t2, run, '<domain>' if d is None else d, port, img, nav_from(o))
    doc = {'schema': 'crane.sim.plan/1', 'domain': cfg.get('name'), 'mode': mode, 'run': str(run),
           'ros_domain_id': d, 'port': port, 'player': player, 'player_argv': player_argv, 'docker_run': docker,
           'unresolved': problems}
    if as_json:
        print(json.dumps(doc, indent=2))
        return 0
    me = config.invoked_as()
    print(f'{me} up (dry run): nothing starts')
    for key in ('domain', 'mode', 'run', 'ros_domain_id', 'port', 'player'):
        print(f'  {key:14s} {doc[key] if doc[key] is not None else "-"}')
    print(f'  {"player argv":14s} {shlex.join(str(a) for a in player_argv)}')
    print(f'  {"docker run":14s} {shlex.join(str(a) for a in docker)}')
    for p in problems:
        print(f'  {"unresolved":14s} {p}')
    print(f'next: {me} up --{mode}' if not problems else f'next: fix the unresolved line(s), then {me} up --{mode}')
    return 0


def up(cfg, t2, run, o):
    """Start the ROS side, wait for its endpoint (stated timeout), start the player, wait for the course."""
    mode = display_mode(o.display)
    as_json = bool(getattr(o, 'json', False))
    say = (lambda m: _say(m, sys.stderr)) if as_json else _say
    me = config.invoked_as()
    ros = t2.get('ros') or {}
    container = ros.get('container')
    current = resolver.parse_current(o.current) if o.current is not None else None
    if o.current is not None and str(o.current).strip() == 'default' and t2.get('tier') != 'T1':
        current = resolver.current_value(t2, 'default')     # the scene's current, spelled out (the player runs still water)
    if t2.get('tier') == 'T1':
        return up_t1(cfg, t2, run, o, current)
    if getattr(o, 'dry_run', False):
        return plan(cfg, t2, run, o, mode, current, as_json)
    if not alive(run) and (run / 'player.pid').exists() and ros_up(container):
        # the player was closed (its window shut) and only the ROS side was left: that world is over, so up clears
        # it instead of refusing (crane sim restart player is the way to keep the ROS side)
        say(f'the last world\'s player has exited; taking its ROS side ({container}) down first')
        down(cfg, t2, run, stream=sys.stderr if as_json else None)
    if alive(run) or ros_up(container):
        status(cfg, t2, run, as_json)
        raise SimError(f'already up; {me} down first')
    refuse_second_t2(t2, run)
    nav = nav_from(o)
    if nav:
        config.nav_words(nav, t2, run)                    # a nav argument the stack cannot take is refused here
    guard = config.heavy(t2)
    if mode == 'headless' and not shutil.which('xvfb-run'):
        raise SimError('headless needs xvfb-run: install xvfb or use --window')
    if container and not shutil.which('docker'):
        raise SimError('no docker on PATH: install docker (the ROS side runs in a container), or --stack none')
    player = config.find_player(t2, o.player)
    d = config.domain_id(t2)
    port = config.port_base(t2) + d
    img = config.image(t2) if container else None
    if img:
        need_image(t2, img)
    args = resolver.resolve(cfg, env=o.env, robot=o.robot, card=o.card, seed=o.seed, profile=o.profile,
                            current=current, sets=o.sets, ros={'ip': ros.get('ip'), 'port': port},
                            extra=o.extra, out=run)
    seed = o.seed if o.seed is not None else t2.get('seed', 0)
    run.mkdir(parents=True, exist_ok=True)
    for p in [*run.glob('player*.log'), run / 'ros.log', run / ((t2.get('truth') or {}).get('file') or 'course_truth.json')]:
        p.unlink(missing_ok=True)
    for n in ('odom', 'rate', 'world', 'nav.args', 'ros.launch', t1.ALIVE):
        (run / n).unlink(missing_ok=True)
    for name, value in (('current', current or 'default'), ('domain', d), ('port', port), ('mode', mode),
                        ('seed', seed), ('player.path', player), ('tier', 'T2'), ('stack', t2.get('stack') or '')):
        (run / name).write_text(f'{value}\n')
    remember(run, o)
    pair_state(cfg, t2, o, say)
    phases = Phases(say)

    # 1. the player, in its own process group (pid == pgid). It goes first: it builds the course without ROS and
    # its connector retries until the endpoint listens. On a shared host it queues on heavy unity, and the ROS side
    # waits for that admission so the stack's memory never counts against the player's own.
    argv = launch_cmd(t2, guard, mode, player, args)
    save_argv(run, 'player.argv', argv)
    psocache.sync(player)                         # last boot's compiled pipeline states, if /tmp lost them
    proc = spawn_player(run, argv, f'{me} {mode}')
    stop = lambda: down(cfg, t2, run, stream=sys.stderr if as_json else None)   # noqa: E731
    if guard:
        say(f'player queued on heavy unity ({mode})')
        if wait_admitted(run, proc) == 'exited':
            _tail(run / 'player-stdout.log')
            stop()
            raise SimError(f'the player exited before it started, see {run}/player-stdout.log', 1)
        phases.mark('queue (heavy)')

    # 2. the ROS side, beside the booting player
    endpoint = None
    if container:
        try:
            start_ros(t2, run, d, port, img, nav, container, say, me, wait=False)
        except SimError:
            stop()
            raise
        endpoint = (port, container, int(ros.get('endpoint_s', 60)))
        phases.mark('ROS container')
    else:
        say('no ROS side (--stack none): the player runs alone')

    # 3. both ready: the endpoint listening and the course built (each with its stated timeout)
    limit = config.ready_s(t2)
    say(f'player starting ({mode}), waiting up to {limit} s for the course')
    outcome = wait_ready(t2, run, proc, limit, endpoint, phases)
    if outcome == 'exited':
        _tail(run / 'player-stdout.log')
        stop()
        raise SimError(f'the player exited, see {run}/player.log', 1)
    if outcome == 'ros-exited':
        _tail(run / 'ros.log')
        stop()
        raise SimError(f'the ROS side exited, see {run}/ros.log', 1)
    if outcome == 'no-endpoint':
        stop()
        raise SimError(f'no endpoint on port {port} in {endpoint[2]} s, see {run}/ros.log', 1)
    if outcome == 'timeout':
        stop()
        raise SimError(f'course not ready in {limit} s, see {run}/player.log and {run}/player-stdout.log', 1)
    phases.report()
    return status(cfg, t2, run, as_json)


class Phases:
    """Wall time of each step of an up, printed as one closing line: where a slow boot went."""

    def __init__(self, say):
        self.say = say
        self.t0 = self.last = time.monotonic()
        self.steps = []

    def mark(self, name):
        now = time.monotonic()
        self.steps.append((name, now - self.last))
        self.last = now

    def report(self):
        steps = ', '.join(f'{n} {s:.1f}' for n, s in self.steps)
        self.say(f'ready in {time.monotonic() - self.t0:.1f} s' + (f' ({steps})' if steps else ''))


ADMITTED = ('slot', 'acquired'), ('grant', 'from the coordinator')


def wait_admitted(run, proc, poll=0.2):
    """Until heavy admits the player (its 'slot N acquired' or 'grant ... from the coordinator' line, or the player's
    own log appears): 'admitted' or 'exited'. No timeout here: heavy has its own (HEAVY_WAIT_S)."""
    while True:
        text = _read(run / 'player-stdout.log')
        if (run / 'player.log').exists() or any(all(w in line for w in words)
                                                for line in text.splitlines() if line.startswith('heavy:')
                                                for words in ADMITTED):
            return 'admitted'
        if proc.poll() is not None:
            return 'exited'
        time.sleep(poll)


def wait_ready(t2, run, proc, limit, endpoint, phases, poll=0.2):
    """The course marker in the player log and (with ENDPOINT = (port, container, seconds)) the endpoint listening,
    whichever comes first: 'ready', 'exited', 'ros-exited', 'no-endpoint' or 'timeout'. The player log is read from
    where the last poll stopped."""
    marker, t0 = t2.get('ready_marker') or '', time.monotonic()
    log, course = LogTail(run / 'player.log'), not marker
    listening_ = endpoint is None
    last_check = 0.0
    while True:
        if not course and marker in log.read():
            course = True
            phases.mark('course built')
        if not listening_:
            port, container, endpoint_s = endpoint
            if listening(port):
                listening_ = True
                phases.mark('ROS endpoint')
            elif time.monotonic() - last_check >= 2:      # docker inspect is slow: every 2 s
                last_check = time.monotonic()
                if not ros_up(container):
                    return 'ros-exited'
            if not listening_ and time.monotonic() - t0 >= endpoint_s:
                return 'no-endpoint'
        if course and listening_:
            return 'ready'
        if proc.poll() is not None:
            return 'exited'
        if time.monotonic() - t0 >= limit:
            return 'timeout'
        time.sleep(poll)


class LogTail:
    """A growing log read from where the last read stopped (a marker split across reads is still found)."""

    def __init__(self, path, keep=4096):
        self.path, self.keep, self.pos, self.tail = Path(path), keep, 0, ''

    def read(self):
        try:
            with open(self.path, 'rb') as f:
                if f.seek(0, 2) < self.pos:      # truncated or replaced: start again
                    self.pos, self.tail = 0, ''
                f.seek(self.pos)
                new = f.read().decode('utf-8', 'replace')
                self.pos = f.tell()
        except OSError:
            return self.tail
        self.tail = (self.tail + new)[-max(self.keep, len(new) + self.keep):]
        return self.tail


def pair_state(cfg, t2, o, say, card=None):
    """The sim's state file (the stack's T2 state; none: nothing to pair) paired with the plant card on every up
    (crane/sim/vstate.py): the vessel_state's corrections, which must be what the card was fitted with, or with
    vessel_state none the card's own pairing. CARD is the card's path (default: --card, else the robot's card;
    neither: the player's default, uncharacterized)."""
    from crane.sim import vstate
    dest = vstate.target(t2.get('state'), config.instance())
    if dest is None:
        return
    value = getattr(o, 'vessel_state', None)
    ref = card or getattr(o, 'card', None) or resolver.robot_cfg(cfg, getattr(o, 'robot', None)).get('card')
    try:
        path = resolver.card_path(cfg, ref) if ref else None
        profile = json.loads(Path(path).read_text()) if path else {}
    except (resolver.ConfigError, OSError, ValueError) as error:
        raise SimError(f'card {ref}: {error}') from None
    try:
        dest, changed, backup = vstate.pair(profile, value, dest,
                                            card_name=f'card {Path(path).stem}' if path else 'the default card')
    except vstate.StateError as error:
        raise SimError(str(error)) from None
    if changed:
        what = value if value and str(value) != 'none' else 'its card'
        say(f'robot state: {dest} paired with {what}' + (f' (was kept as {backup.name})' if backup else ''))


def start_ros(t2, run, d, port, img, nav, container, say, me, wait=True):
    """The ROS side, logged to the state dir; with WAIT, wait for its endpoint (stated timeout)."""
    ros = t2.get('ros') or {}
    subprocess.run(['docker', 'rm', '-f', container], capture_output=True, timeout=60)
    prepare_dirs(t2, run)
    docker = docker_args(t2, run, d, port, img, nav)
    save_nav(run, t2, d, port, nav)
    save_argv(run, 'ros.docker', docker)
    out = subprocess.run(docker, capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        last = (out.stderr.strip().splitlines() or [''])[-1]
        raise SimError(f'docker run failed (exit {out.returncode}): {last}; check the image: docker image ls {img}', 1)
    say(f'ROS side starting (domain {d}, endpoint port {port}, log {run}/ros.log)')
    if not wait:
        return
    limit, t0 = int(ros.get('endpoint_s', 60)), time.monotonic()
    while not listening(port):
        if not ros_up(container):
            _tail(run / 'ros.log')
            raise SimError(f'the ROS side exited, see {run}/ros.log', 1)
        if time.monotonic() - t0 >= limit:
            raise SimError(f'no endpoint on port {port} in {limit} s, see {run}/ros.log; then {me} down', 1)
        time.sleep(0.2)


def remember(run, o):
    """recipe.json: which sim this is and who started it, so a later up can reuse it (crane/sim/place.py)."""
    if getattr(o, 'recipe', None) is not None:
        from crane.sim import place
        place.write(run, o.recipe, place.caller())


def need_image(t2, img, say=None):
    """The stack's image is on this machine: fetched now when it is not (crane/images.py: a pull, or crane's own
    bridge built from its dir), else one line naming how to get it."""
    from crane import images
    if images.present(img):
        return
    build = ((t2.get('ros') or {}).get('image') or {}).get('build')
    say = say or (lambda m: _say(m, sys.stderr))
    say(f'{img} is not on this machine yet; getting it once (crane images pull does this ahead of time)')
    if images.fetch(img, build, say=say, stream=sys.stderr) == 'failed':
        fix = f'docker build -t {img} {paths.ROOT / build}' if build else f'docker pull {img}'
        raise SimError(f'no image {img} on this machine: {fix}')


def up_t1(cfg, sec, run, o, current):
    """The T1 world: write the node's config, start the ROS container with the node beside the launch, wait for the
    node's ready line (stated timeout). No player, no endpoint."""
    as_json = bool(getattr(o, 'json', False))
    say = (lambda m: _say(m, sys.stderr)) if as_json else _say
    me = config.invoked_as()
    container = sec['ros']['container']
    dry = getattr(o, 'dry_run', False)
    if not dry and (alive(run) or ros_up(container)):
        status(cfg, sec, run, as_json)
        raise SimError(f'already up; {me} down first')
    if not dry and not shutil.which('docker'):
        raise SimError('no docker on PATH: install docker (the ROS side runs in a container)')
    problems = []

    def get(fn, *a, placeholder):
        if not dry:
            return fn(*a)
        try:
            return fn(*a)
        except SimError as error:
            problems.append(str(error))
            return placeholder
    if current is None and t1.parse_world(sec, getattr(o, 'world', None)):
        current = '0'                           # a pool has still water unless --current says otherwise
    d = get(config.domain_id, sec, placeholder='<domain>')
    img = get(config.image, sec, placeholder='<image>')
    seed = o.seed if o.seed is not None else sec.get('seed', 0)
    run.mkdir(parents=True, exist_ok=True)
    if not dry:
        for p in [*run.glob('player*.log'), run / 'ros.log', run / t1.LOG, run / t1.ALIVE, run / 'port',
                  run / 'player.pid', run / 'player.argv', run / 'player.path',
                  run / ((sec.get('truth') or {}).get('file') or 'course_truth.json')]:
            p.unlink(missing_ok=True)
    if dry:                                     # the course goes to a scratch file: a running world keeps its own
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc = t1.resolve(cfg, sec, run, o, current, truth=Path(tmp) / 'course_truth.json')
    else:
        doc = t1.resolve(cfg, sec, run, o, current)
    nav = nav_from(o)
    docker = docker_args(sec, run, d, '', img, nav)
    if dry:
        plan_doc = {'schema': 'crane.sim.plan/1', 'domain': cfg.get('name'), 'tier': 'T1', 'odom': doc['odom'],
                    'rate': doc['rate'], 'run': str(run), 'ros_domain_id': None if problems else d,
                    'docker_run': docker, 'card': doc['card'], 'course': doc['course'],
                    'course_source': doc['course_source'], 'current': doc['current'], 'lever': doc['lever'],
                    'unresolved': problems}
        if as_json:
            print(json.dumps(plan_doc, indent=2))
            return 0
        import shlex
        print(f'{me} up --tier T1 (dry run): nothing starts')
        for key in ('domain', 'odom', 'rate', 'run', 'ros_domain_id', 'card', 'course', 'course_source', 'current'):
            print(f'  {key:14s} {plan_doc[key] if plan_doc[key] is not None else "-"}')
        print(f'  {"docker run":14s} {shlex.join(str(a) for a in docker)}')
        for p in problems:
            print(f'  {"unresolved":14s} {p}')
        print(f'next: {me} up --tier T1' if not problems else f'next: fix the unresolved line(s), then {me} up --tier T1')
        return 0
    t1.write(run, doc)
    for n in ('nav.args', 'ros.launch'):
        (run / n).unlink(missing_ok=True)
    save_nav(run, sec, d, '', nav)
    world_name = t1.world_text((doc['pool']['length'], doc['pool']['width']) if doc.get('pool') else None)
    for name, value in (('tier', 'T1'), ('odom', doc['odom']), ('rate', f"{doc['rate']:g}"), ('world', world_name),
                        ('domain', d),
                        ('mode', 'headless'), ('seed', seed), ('current', current or 'default'),
                        ('stack', sec.get('stack') or '')):
        (run / name).write_text(f'{value}\n')
    remember(run, o)
    pair_state(cfg, sec, o, say, doc['card'])
    need_image(sec, img)
    subprocess.run(['docker', 'rm', '-f', container], capture_output=True, timeout=60)
    prepare_dirs(sec, run)
    save_argv(run, 'ros.docker', docker)
    out = subprocess.run(docker, capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        last = (out.stderr.strip().splitlines() or [''])[-1]
        raise SimError(f'docker run failed (exit {out.returncode}): {last}; check the image: docker image ls {img}', 1)
    limit = int(sec.get('ready_s') or 60)
    say(f"ROS side and T1 node starting (domain {d}, odom {doc['odom']}, {t1.rate_text(doc['rate'])}, course "
        f"{doc['course']} from {doc['course_source']}, log {run}/{t1.LOG}), waiting up to {limit} s for the world")
    outcome = wait_world(sec, run, limit)
    if outcome != 'ready':
        _tail(run / t1.LOG)
        down(cfg, sec, run, stream=sys.stderr if as_json else None)
        why = 'the ROS side exited' if outcome == 'exited' else f'the T1 node not ready in {limit} s'
        raise SimError(f'{why}, see {run}/{t1.LOG} and {run}/ros.log', 1)
    return status(cfg, sec, run, as_json)


def wait_world(sec, run, limit):
    """Poll once a second until the T1 node's ready line is in its log: 'ready', 'exited' (the container went) or
    'timeout' after limit s."""
    marker, container, t0 = sec.get('ready_marker') or '', sec['ros']['container'], time.monotonic()
    while True:
        try:
            if marker and marker in (run / t1.LOG).read_text(errors='replace'):
                return 'ready'
        except OSError:
            pass
        if not ros_up(container):
            return 'exited'
        if time.monotonic() - t0 >= limit:
            return 'timeout'
        time.sleep(1)


def prepare_dirs(t2, run):
    """The host dirs the ROS container mounts, made before docker run."""
    ros = t2.get('ros') or {}
    values = {'ws': ros.get('workspace') or '', 'run': run, 'dock': config.dock(t2) or '', 'home': config.home()}
    for p in ros.get('dirs') or []:
        Path(config.subst(p, **values)).mkdir(parents=True, exist_ok=True)


def nav_from(o):
    """The nav arguments up was given (--nav NAME:=VALUE, --nav-args 'A:=x B:=y'), as {name: value}."""
    return config.parse_nav(getattr(o, 'nav', None), getattr(o, 'nav_args', None))


def read_nav(run):
    """The nav arguments the world was started (or last restarted) with, {} when none."""
    try:
        return json.loads((run / 'nav.args').read_text())
    except (OSError, ValueError):
        return {}


def save_nav(run, t2, d, port, nav):
    """Keep what restart needs: the launch the world started with (before nav args), and the nav args."""
    (run / 'ros.launch').write_text(base_launch(t2, port) + '\n')
    if nav:
        (run / 'nav.args').write_text(json.dumps(nav) + '\n')


def refuse_second_t2(t2, run):
    """An instance's T2 world needs the one Unity player to be free: refuse while another T2 world runs."""
    n = config.instance()
    if not n:
        return
    name = (t2.get('ros') or {}).get('container') or f'sim_up_ros_{n}'   # --stack none: no ROS container of its own
    base = name[:-len(f'_{n}')]
    others = [(config.state_base(), base)] + [(config.state_base() / str(i), f'{base}_{i}')
                                               for i in config.instances() if i != n]
    for path, container in others:
        if path != run and _read(path / 'tier') != 'T1' and (alive(path) or ros_up(container)):
            raise SimError(f'a T2 world is already running ({container}): the one Unity player runs one at a time; '
                           f'{config.invoked_as()} down first, or use --tier T1 for side-by-side worlds')


def save_argv(run, name, argv):
    """The resolved argv of what up started, for crane sim restart (identical args)."""
    (run / name).write_text(json.dumps([str(a) for a in argv]) + '\n')


def saved_argv(run, name):
    """The argv up saved, or None."""
    try:
        argv = json.loads((run / name).read_text())
    except (OSError, ValueError):
        return None
    return argv if isinstance(argv, list) and argv else None


def spawn_player(run, argv, who):
    """Start the player argv in its own process group (pid == pgid) with its stdout logged; writes player.pid."""
    env = dict(os.environ, HEAVY_WHO=who)
    with open(run / 'player-stdout.log', 'wb') as log:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env,
                                start_new_session=True)
    (run / 'player.pid').write_text(f'{proc.pid}\n')
    return proc


def wait_course(t2, run, proc, limit, poll=0.2):
    """Until the ready_marker is in the player log (read where the last poll stopped): 'ready', 'exited' or
    'timeout' after limit s."""
    marker, t0 = t2.get('ready_marker') or '', time.monotonic()
    log = LogTail(run / 'player.log')
    while True:
        if marker and marker in log.read():
            return 'ready'
        if proc.poll() is not None:
            return 'exited'
        if time.monotonic() - t0 >= limit:
            return 'timeout'
        time.sleep(poll)


LOGS = {'player': 'player.log', 'stdout': 'player-stdout.log', 'ros': 'ros.log', 't1': t1.LOG}


def logs(run, which=(), lines=40, tier='T2'):
    """The last LINES of each log (the tier's by default), each under its path."""
    shown = 0
    for key in which or (('t1', 'ros') if tier == 'T1' else ('player', 'stdout', 'ros')):
        path = run / LOGS[key]
        print(f'==> {path} <==')
        try:
            text = path.read_text(errors='replace').splitlines()
            print('\n'.join(text[-lines:]) if text else '(empty)')
            shown += 1
        except OSError:
            print('(none yet)')
    if not shown:
        print(f'next: {config.invoked_as()} up   (no logs in {run})')
    return 0
