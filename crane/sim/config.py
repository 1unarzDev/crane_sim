"""Where crane sim's settings come from: the environment, the host tooling's profiles, the domain config.

The domain's ``tiers.T2.host`` block (laid in by the stack, crane/sim/stacks.py) names the host tooling the world stands in for (its checkout, its robot
profiles, the env that marks a ROS_DOMAIN_ID as its own, its heavy guard and its up command); ``tiers.T2.ros.image``
names the image env. crane's own env: SIM_UP_ROBOT (SIM_UP_VESSEL, its old name), SIM_UP_RUN (~/.cache/sim_up), SIM_UP_READY_S, CRANE_PLAYER,
HEAVY (default crane's bin/heavy; ``none`` runs bare), CRANE_SIM_AS (the name messages carry; the sim_up shim sets it).
"""

import json
import os
import re
import shlex
import zlib
from pathlib import Path

from crane import paths
from crane.player import ConfigError, load_domain, tier_cfg

PROG = 'sim_up'          # the status header and the state dir keep sim_up's names (the host tooling reads them)
_AS = {'name': 'crane sim'}


def invoked_as():
    """The name messages and fixes carry: 'crane sim', or 'sim_up' when the sim_up shim ran it."""
    return _AS['name']


def set_invoked_as(name):
    _AS['name'] = name or 'crane sim'


class SimError(Exception):
    """A one-line failure: the message names the cause and the fix. code 2 config/usage, 1 the world failed."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def home():
    return Path(os.environ.get('HOME') or Path.home())


def state_base():
    """The state root (SIM_UP_RUN, default ~/.cache/sim_up): the world without an instance lives here."""
    return Path(os.environ.get('SIM_UP_RUN') or home() / '.cache' / PROG)


def run_dir():
    """The state dir: pids, logs, the course truth. An instance N has its own, state_base()/N."""
    n = instance()
    return state_base() / str(n) if n else state_base()


_INSTANCE = {'n': None, 'hashed': False}


def instance():
    """The parallel-world number (1, 2, ...) this process works on, or None (the one world)."""
    return _INSTANCE['n']


def set_instance(value, hashed=False):
    """Set the instance from --instance or CRANE_SIM_INSTANCE (a whole number; 0 or None is the default world);
    hashed: it was hashed from a CRANE_ISOLATION_ID name, so its domain is picked among the free ones."""
    _INSTANCE['hashed'] = bool(hashed)
    if value in (None, ''):
        _INSTANCE['n'] = None
        return
    try:
        n = int(str(value))
    except ValueError:
        n = 0
    if n < 0 or str(value).strip().lstrip('+') != str(n):
        raise SimError(f'--instance wants a whole number, 0 (the default world) or more, got {value}')
    _INSTANCE['n'] = n or None          # 0 is the default world: domain base, sim_up_ros, the legacy state dir


def env_instance():
    """(instance, hashed) the environment names: CRANE_SIM_INSTANCE, else the cluster worker's CRANE_ISOLATION_ID (a
    whole number, else its text hashed to 1..100, hashed True), else (None, False)."""
    if os.environ.get('CRANE_SIM_INSTANCE'):
        return os.environ['CRANE_SIM_INSTANCE'], False
    iso = (os.environ.get('CRANE_ISOLATION_ID') or '').strip()
    if not iso:
        return None, False
    if iso.isdigit() and int(iso) >= 1:
        return iso, False
    return zlib.crc32(iso.encode()) % 100 + 1, True


def port_base(t2):
    """The ROS-TCP endpoint's port base: CRANE_PORT_BASE when set, else tiers.T2.ros.port_base (10000)."""
    try:
        return int(os.environ.get('CRANE_PORT_BASE') or (t2.get('ros') or {}).get('port_base', 10000))
    except ValueError:
        raise SimError(f"CRANE_PORT_BASE={os.environ['CRANE_PORT_BASE']} is not a number") from None


def instances():
    """The instance numbers that have a state dir (digit-named folders in the state root)."""
    try:
        return sorted(int(p.name) for p in state_base().iterdir() if p.name.isdigit() and p.is_dir())
    except OSError:
        return []


def with_instance(t2):
    """T2 section for the running instance: its container is NAME_N (a copy; the section itself stays)."""
    n = instance()
    if not n or not (t2.get('ros') or {}).get('container'):
        return t2
    return {**t2, 'ros': {**t2['ros'], 'container': f"{t2['ros']['container']}_{n}"}}


NAV_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_.]*$')


def parse_nav(words, nav_args=()):
    """NAME:=VALUE words (plus --nav-args strings of several) as {name: value}; a bad word is one line, code 2."""
    flat = list(words or [])
    for text in nav_args or ():
        try:
            flat += shlex.split(text)
        except ValueError as error:
            raise SimError(f'--nav-args {text!r}: {error}; give NAME:=VALUE words, e.g. --nav-args "preset:=pool"') from None
    out = {}
    for word in flat:
        name, sep, value = word.partition(':=')
        if not sep or not NAV_NAME.match(name):
            raise SimError(f'{word!r} is not NAME:=VALUE (e.g. preset:=pool)')
        if "'" in value:
            raise SimError(f'{word!r}: a quote in a value cannot be passed to the launch')
        out[name] = value
    return out


def mounts(t2, run):
    """[(host path, container path)] of the stack's ros.mounts, as filled for this world."""
    ros = t2.get('ros') or {}
    values = {'ws': ros.get('workspace') or '/workspace', 'run': run, 'dock': dock(t2) or '', 'home': home()}
    out = []
    for m in ros.get('mounts') or []:
        host, _, there = subst(m, **values).partition(':')
        if host and there:
            out.append((host.rstrip('/'), there.split(':')[0].rstrip('/')))
    return out


def container_path(t2, run, value):
    """A nav argument value as the ROS container sees it. A host path under one of the stack's mounts is mapped to
    the container's side; any other path under $HOME is refused (the container cannot see it); anything else (a
    name, a container path) passes unchanged."""
    if not str(value).startswith(('/', '~')):
        return value
    path = str(home()) + value[1:] if value.startswith('~') else value
    for root, there in sorted(mounts(t2, run), key=lambda m: -len(m[0])):
        if path == root or path.startswith(root + '/'):
            return there + path[len(root):]
    host = str(home()).rstrip('/')
    if path == host or path.startswith(host + '/'):
        where = ', '.join(r for r, _ in mounts(t2, run)) or 'a mounted dir'
        raise SimError(f'{value} is not visible inside the ROS container: put the file under {where}')
    return value


def nav_words(nav, t2, run):
    """Nav {name: value} as the launch's trailing ' NAME:=VALUE' words (values mapped for the container); '' without
    nav. A stack that runs no launch takes none."""
    if not nav:
        return ''
    if not (t2.get('ros') or {}).get('launch'):
        raise SimError(f"the {t2.get('stack') or 'chosen'} stack runs no launch: navigation arguments cannot be passed")
    return ''.join(' ' + shlex.quote(f'{k}:={container_path(t2, run, v)}') for k, v in nav.items())


def _host(t2):
    return (t2 or {}).get('host') or {}


def _expand(text, **values):
    text = subst(text or '', **values)
    return str(home()) + text[1:] if text.startswith('~') else text


def _setting(spec, **values):
    """A host setting {env, default}: $env when set, else default ({name} and a leading ~ expanded)."""
    spec = spec if isinstance(spec, dict) else {'default': spec}
    value = os.environ.get(spec['env']) if spec.get('env') else None
    return _expand(value or spec.get('default') or '', **values)


def dock(t2):
    """The host tooling's checkout (tiers.T2.host.dock), or None when the domain names none."""
    d = _setting(_host(t2).get('dock'))
    return Path(d) if d else None


def default_domain():
    """config/sim.yaml's ``domain:`` (flat key), else boat."""
    try:
        for line in (paths.CONFIG / 'sim.yaml').read_text().splitlines():
            if line.startswith('domain:'):
                return line.split(':', 1)[1].split('#')[0].strip() or 'boat'
    except OSError:
        pass
    return 'boat'


def domain(name=None, tier=None, odom=None):
    """(domain config, its sim section); SimError(2) naming the fix when either is missing.

    The sim section is tiers.T2, or for T1 tiers.T2 overlaid with tiers.T1.sim (its ros.launch and
    ros.ready_nodes picked for the odom mode), with ``tier`` (and ``odom``) set. tier None: the running world's
    (the state dir's ``tier``), else T2."""
    tier = tier or state_tier()
    cfg, section = _domain(name, tier, odom)
    return cfg, with_instance(section)


_STACK = {'name': None}


def set_stack(name):
    """The stack up starts (the recipe's); None: the running world's (the state dir's ``stack``), else auto."""
    _STACK['name'] = name or None


def stack_of(cfg):
    """(stack, why): the one set for up, else the running world's, else the domain's default on this machine."""
    from crane.sim import stacks
    wanted = _STACK['name'] or _state('stack') or None
    if not wanted and any(_state(f) for f in ('domain', 'tier', 'player.path', 'player.pid', 'ros.docker')):
        # a world started before stacks (its state dir names none): the domain's legacy stack
        wanted = (cfg.get('stacks') or {}).get('legacy')
    try:
        return stacks.choose(cfg, wanted)
    except stacks.StackError as error:
        raise SimError(str(error)) from None


def _domain(name, tier, odom):
    from crane.sim import stacks
    try:
        cfg = load_domain(name or default_domain())
        cfg = stacks.apply(cfg, stack_of(cfg)[0])
        t2 = tier_cfg(cfg, 'T2')
    except ConfigError as error:
        worlds = _t2_domains()
        fix = f'; next: {invoked_as()} up --domain {worlds[0]}' if worlds and worlds[0] != name else ''
        raise SimError(f'{error}{fix}') from None
    if tier == 'T2':
        return cfg, t2
    if t2.get('stack') == 'none':
        raise SimError('the T1 world runs its node in a container: --stack bridge or a team stack, not none')
    return cfg, t1_section(cfg, t2, odom or _state('odom'))


def _state(name):
    try:
        return (run_dir() / name).read_text().strip()
    except OSError:
        return ''


def state_tier():
    """The running (or last) world's tier from the state dir: T1 or T2 (the default)."""
    return 'T1' if _state('tier') == 'T1' else 'T2'


ODOM = ('sensors', 'truth')


def t1_section(cfg, t2, odom=None):
    """tiers.T2 overlaid with tiers.T1.sim for ODOM (default the section's odom): the T1 world's sim section."""
    t1 = ((cfg.get('tiers') or {}).get('T1') or {}).get('sim')
    if not t1:
        raise SimError(f"domain {cfg.get('name', '?')} has no tiers.T1.sim (config/domains/{cfg.get('name')}.yaml): "
                       f'its T1 runs no ROS world; {invoked_as()} up runs its T2 world')
    odom = odom or t1.get('odom') or 'sensors'
    if odom not in ODOM:
        raise SimError(f"--odom wants {' or '.join(ODOM)}, got {odom}")
    ros = {**(t2.get('ros') or {}), **(t1.get('ros') or {})}
    for key in ('launch', 'ready_nodes'):
        if isinstance(ros.get(key), dict):
            ros[key] = ros[key].get(odom)
    return {**t2, **t1, 'ros': ros, 'tier': 'T1', 'odom': odom}


def _t2_domains():
    """The domains whose config has a T2 world (a tiers.T2 with a scene)."""
    found = []
    for path in sorted(paths.DOMAINS.glob('*.yaml')):
        try:
            tier_cfg(load_domain(path.stem), 'T2')
            found.append(path.stem)
        except Exception:          # an unreadable domain file is someone else's error
            continue
    return found


def robot(t2):
    """The robot profile the sim stands for: SIM_UP_ROBOT, else the stack's ``robot`` (``vessel``, its old name),
    else sim. SIM_UP_VESSEL is the old name of SIM_UP_ROBOT."""
    return (os.environ.get('SIM_UP_ROBOT') or os.environ.get('SIM_UP_VESSEL') or t2.get('robot') or t2.get('vessel')
            or 'sim')


def robot_envs(t2):
    """The host's env vars that name its selected robot: host.robot_env, then host.vessel_env (its old name)."""
    host = _host(t2)
    return [v for v in dict.fromkeys((host.get('robot_env'), host.get('vessel_env'))) if v]


DISCOVERY = 'LOCALHOST'


def discovery(t2):
    """The ROS side's ROS_AUTOMATIC_DISCOVERY_RANGE: ros.discovery, else LOCALHOST (a sim on a robot's network stays
    on loopback); ros.discovery none or '' leaves it to the image."""
    value = (t2.get('ros') or {}).get('discovery', DISCOVERY)
    return None if value in (None, '', 'none') else str(value)


def container_env(t2):
    """The robot env the ROS container gets beside its domain: the discovery range, and the robot's name under
    host.robot_env when the stack declares one (so the host tooling inside resolves the sim robot)."""
    out = []
    if discovery(t2):
        out.append(f'ROS_AUTOMATIC_DISCOVERY_RANGE={discovery(t2)}')
    if _host(t2).get('robot_env'):
        out.append(f"{_host(t2)['robot_env']}={robot(t2)}")
    return out


def profiles_root(t2):
    """host.profiles: its env, else the last KEY= line of its file, else its default; None when unnamed."""
    spec = _host(t2).get('profiles') or {}
    p = os.environ.get(spec['env']) or '' if spec.get('env') else ''
    f = spec.get('file') or {}
    if not p and f.get('key'):
        try:
            key = f'{f["key"]}='
            found = [line[len(key):] for line in Path(_setting(f)).read_text().splitlines() if line.startswith(key)]
            p = found[-1] if found else ''
        except OSError:
            p = ''
    p = _expand(p or spec.get('default') or '', dock=dock(t2) or '')
    return Path(p) if p else None


def _hint(t2, how):
    up = _host(t2).get('up')
    return f' ({how} {up})' if up else ''


MAX_DOMAIN = 101       # ROS 2's domains on Linux are 0..101 (and 215..232); above, the DDS ports collide


def domain_id(t2):
    """The sim's ROS_DOMAIN_ID: the sim's base minus the instance number (instance 0 is the base, 101 by default;
    then 100, 99, ...), so every instance stays in 0..101. Never a robot's: a domain that another robot profile
    names is refused, whatever the environment says."""
    n = instance() or 0
    if n:
        try:
            base = _base_domain(t2, trust=False)        # the profile's base, so an instance's export is not counted twice
        except SimError:
            base = _base_domain(t2)
        d = base - n
        if _INSTANCE['hashed']:     # a cluster job's hashed name: the n-th free domain below the base, never refused
            robots = robot_domains(t2)
            free = [x for x in range(min(base, MAX_DOMAIN + 1) - 1, -1, -1) if x not in robots]
            d = free[(n - 1) % len(free)] if free else d
    else:
        d = _base_domain(t2)
    if not 0 <= d <= MAX_DOMAIN:
        raise SimError(f'ROS domain {d} is outside 0..{MAX_DOMAIN}' + (f' (instance {n} counts down from the base)'
                       if n else '') + ': use a lower instance, or a base of at most 101')
    robots = robot_domains(t2)
    if d in robots:
        raise SimError(f'ROS domain {d} is the {robots[d]} robot\'s: the sim never shares a robot\'s domain; '
                       f'run it as {_host(t2).get("up") or "crane sim up"} (or unset ROS_DOMAIN_ID)')
    return d


def _trusted_export(t2):
    """An exported ROS_DOMAIN_ID counts only when the host tooling exported it for the sim robot itself (one of
    host.robot_env / vessel_env names it); a shell on a real robot exports that robot's domain."""
    return any(os.environ.get(var) == robot(t2) for var in robot_envs(t2))


def _profiles_named(t2):
    """True when the host's profile set is named explicitly (its env, or its key in its file), not just defaulted."""
    spec = _host(t2).get('profiles') or {}
    if spec.get('env') and os.environ.get(spec['env']):
        return True
    f = spec.get('file') or {}
    try:
        return bool(f.get('key')) and any(line.startswith(f'{f["key"]}=') for line in Path(_setting(f)).read_text().splitlines())
    except OSError:
        return False


def _network_domain(path):
    """The last ROS_DOMAIN_ID=N line of a network.env, or None (no file, no line, an empty value)."""
    try:
        ids = [m.group(1) for m in (re.match(r'ROS_DOMAIN_ID=([0-9]*)', line) for line in path.read_text().splitlines()) if m]
    except OSError:
        return None
    return int(ids[-1]) if ids and ids[-1] else None


def robot_domains(t2):
    """{ROS_DOMAIN_ID: robot} of every other robot profile in the host's profile set ({} without one)."""
    root, own = profiles_root(t2), robot(t2)
    out = {}
    try:
        files = sorted(root.glob('*/network.env')) if root and root.is_dir() else []
    except OSError:
        files = []
    for f in files:
        d = _network_domain(f)
        if f.parent.name != own and d is not None:
            out.setdefault(d, f.parent.name)
    return out


def crane_domain_base():
    """config/sim.yaml's ``ros_domain_base:`` (flat key), else 101: the sim's domain with no host profiles."""
    try:
        for line in (paths.CONFIG / 'sim.yaml').read_text().splitlines():
            if line.startswith('ros_domain_base:'):
                return int(line.split(':', 1)[1].split('#')[0].strip())
    except (OSError, ValueError):
        pass
    return 101


def _base_domain(t2, trust=True):
    """The exported ROS_DOMAIN_ID when the host tooling exported it for the sim robot (host.robot_env), else the
    sim robot profile's network.env, else (no profile set on this machine) crane's own base (config/sim.yaml)."""
    d = os.environ.get('ROS_DOMAIN_ID') or ''
    if trust and d and _trusted_export(t2):
        if not d.isdigit():
            raise SimError(f'ROS_DOMAIN_ID={d} is not a number{_hint(t2, "it is exported by")}')
        return int(d)
    name, root = robot(t2), profiles_root(t2)
    if root is None or (not root.is_dir() and not _profiles_named(t2)):
        return crane_domain_base()                     # crane on its own: no host tooling here
    f = root / name / 'network.env'
    if not f.is_file():
        raise SimError(f"no {f}: the {name} robot profile names the sim's ROS_DOMAIN_ID{_hint(t2, 'or run it as')}")
    found = _network_domain(f)
    if found is None:
        raise SimError(f'{f} has no ROS_DOMAIN_ID: add ROS_DOMAIN_ID=N to it')
    return found


def shared_host():
    """This machine runs agents or batch jobs beside people, so a player queues on bin/heavy by default:
    the host has a heavy overlay (~/.config/crane/heavy.yaml) or its runners.yaml names a grants runner
    (crane/jobs/runner.py). Without either (a member's laptop, a release install) the player starts at once."""
    if (Path(os.environ.get('HOME') or Path.home()) / '.config' / 'crane' / 'heavy.yaml').is_file():
        return True
    try:
        from crane.jobs import runner
        return bool(runner.config().get('grants'))
    except Exception:          # a broken runners.yaml is crane jobs' error, not the sim's
        return False


def heavy(t2):
    """The guard argv prefix: HEAVY, else on a shared host crane's bin/heavy (else host.heavy), else none;
    HEAVY=none: [], HEAVY=on: the default guard even on a personal machine."""
    h = os.environ.get('HEAVY') or ''
    if h == 'on':
        h = ''
    elif not h and not shared_host():
        return []
    if not h:
        h = str(paths.HEAVY)
        fallback = _host(t2).get('heavy')
        if not os.access(h, os.X_OK) and fallback:
            h = _expand(fallback, dock=dock(t2) or '')
    if h == 'none':
        return []
    if not os.access(h, os.X_OK):
        raise SimError(f'no heavy guard at {h}: set HEAVY=/path/to/heavy (HEAVY=none runs bare)')
    return [h, 'unity']


def image(t2):
    """The ROS image: $ros.image.env, else the host checkout's compose ${ENV:-IMAGE} default, its override file
    first (docker-compose.override.yml beside it, as docker compose reads it: astro's setup writes this machine's
    image there, e.g. the cuda one)."""
    spec = (t2.get('ros') or {}).get('image') or {}
    var = spec.get('env')
    if var and os.environ.get(var):
        return os.environ[var]
    root = dock(t2)
    compose = root / (spec.get('compose') or '.devcontainer/docker-compose.yml') if root else None
    files = [compose.with_name(compose.stem + '.override' + compose.suffix), compose] if compose and var else []
    for path in files:
        try:
            for line in path.read_text().splitlines():
                m = re.search(r'\$\{' + re.escape(var) + r':-([^}]*)\}', line)
                if m:
                    return m.group(1)
        except OSError:
            pass
    if spec.get('default'):
        return str(spec['default'])
    if not var:
        raise SimError('no ROS image: name its env in tiers.T2.ros.image.env of config/domains/DOMAIN.yaml')
    raise SimError(f'no dev image ({var}): set {var}=IMAGE or check {compose}')


def has_flag(player, flag):
    """A managed assembly beside the player holds the flag (UTF-16LE, as .NET stores string literals)."""
    needle = flag.encode('utf-16-le')
    for dll in Path(player).parent.glob('*_Data/Managed/*.dll'):
        try:
            if needle in dll.read_bytes():
                return True
        except OSError:
            continue
    return False


def find_player(t2, given=None):
    """--player / CRANE_PLAYER, then in a checkout crane's build, the phase-1 player link and the installed player
    (crane update); a release takes its installed player before the others (an old phase-1 link on the machine
    is another crane's): the first that knows the flag."""
    flag = t2.get('required_flag') or ''
    env = given or os.environ.get('CRANE_PLAYER') or ''
    phase1 = home() / '.cache' / 'crane-phase1' / 'player' / 'CRANE.x86_64'
    store = home() / '.local' / 'share' / 'crane' / 'player' / 'current' / 'CRANE.x86_64'
    local = [str(paths.PLAYER_BUILD / 'CRANE.x86_64'), str(phase1)]
    order = [*local, str(store)] if paths.IS_CHECKOUT else [str(store), *local]
    for c in [p for p in (env, *order) if p]:
        if os.path.isfile(c) and os.access(c, os.X_OK) and (not flag or has_flag(c, flag)):
            return c
    raise SimError(f'no player with {flag} (tried {env + " " if env else ""}{paths.PLAYER_BUILD}, '
                   f'~/.cache/crane-phase1/player, ~/.local/share/crane/player/current); build one (crane build player), '
                   'install the release one (crane update --player-only) or set CRANE_PLAYER=/path/CRANE.x86_64')


def ready_s(t2):
    v = os.environ.get('SIM_UP_READY_S') or t2.get('ready_s') or 300
    try:
        return int(v)
    except ValueError:
        raise SimError(f'SIM_UP_READY_S wants seconds, got {v!r}') from None


def subst(text, **values):
    """{name} tokens in a config string (plain replace, so JSON braces stay)."""
    text = str(text)
    for k, v in values.items():
        text = text.replace('{' + k + '}', str(v))
    return text
