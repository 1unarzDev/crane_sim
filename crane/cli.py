"""crane NOUN [VERB]: argparse built from the command registry (crane/commands.py), and the dispatch.

Stdlib only; each command's module is imported when it runs. Global flags (--json, --quiet, --dry-run) go before
the noun or after the verb, on commands that take them.
"""

import argparse
import re
import shutil
import sys
import textwrap

from crane import commands as reg
from crane import output, paths

TOP = 'crane: simulators and experiments for robots (boat, sub, drones, modular).'

GLOSSARY = (
    ('tier', 'how detailed a simulation is. T0 abstract (no physics) and T1 dynamic (physics) are the light '
             'simulators: no graphics, many seeds a second. T2 unity is the full 3-D simulator, run in real time with '
             "the robot's own software. --tier takes T0|T1|T2 or abstract|dynamic|unity."),
    ('ROS', 'the robot software framework; in T2 the same navigation software as on the boat drives.'),
    ('domain', 'a kind of robot world (boat, sub, drones, modular, toy); --domain picks one.'),
    ('seed', 'a number that fixes the random parts (course layout, noise): the same seed, the same run.'),
    ('run', 'one simulated episode for one seed, saved in its own folder.'),
    ('plant card', "a robot's physics numbers (mass, drag, thrust...) measured on the water."),
    ('bundle', 'the .tgz file astro saves after a day of testing; crane fit reads it.'),
    ('study', 'a planned experiment: several settings over many seeds, compared fairly.'),
    ('held-out', 'seeds kept back for the final test; crane refuses to run them unless you confirm.'),
    ('runner', 'where crane jobs sends a study\'s runs: this computer, another over ssh, or a shared pool '
               '(~/.config/crane/runners.yaml).'),
    ('astro', 'the field-testing tool used on the water; crane reads the files it records.'),
)

EXAMPLES = (
    ('crane doctor', 'check this computer; says what to run next'),
    ('crane sim up', 'start the 3-D simulator and wait until it is ready'),
    ('crane run --domain toy --seeds 0:3', 'simulate seeds 0, 1 and 2 in the light simulator'),
    ('crane run --domain boat --tier T1 --seeds 0:2', "the boat's course with physics, seeds 0 and 1"),
    ('crane view --live --domain boat --tier T1 --seed 3', 'try settings live with sliders in a window'),
    ('crane help', 'every command; crane NOUN VERB --help for one'),
)

EXIT_CODES = ('exit codes: 0 ok, 1 something failed (a FAIL verdict too), 2 a mistake in the command or config, '
              '75 a wait ran out of time')

TOP_EXAMPLES = '\n'.join(['examples:', *(f'  {cmd:<56}{what}' for cmd, what in EXAMPLES), '', EXIT_CODES])

FLAG_PARAMS, FLAG_OF, params_of = reg.FLAG_PARAMS, reg.FLAG_OF, reg.params_of


def _repo():
    from crane.update import published
    return published('repo') or 'REPO_URL'


def first_sentence(text):
    return re.split(r'(?<!e\.g\.)(?<!i\.e\.)(?<=[.?])\s', text, maxsplit=1)[0].rstrip('.')


def _type(param):
    from crane import select

    def checked(fn):
        def parse(text):
            try:
                return fn(text)
            except select.SelectError as error:
                raise argparse.ArgumentTypeError(str(error)) from None
        parse.__name__ = param.type
        return parse
    return {'int': int, 'float': float, 'tier': checked(select.parse_tier),
            'env': checked(lambda t: select.parse_env(t) and t)}.get(param.type)


def _help_text(param):
    text = param.description
    if param.default not in (None, False, [], ()) and 'default' not in text:
        dot = text.endswith('.')
        text = text.rstrip('.') + f' (default {param.default})' + ('.' if dot else '')
    return text.replace('%', '%%')


def add_param(parser, param, groups):
    target = parser
    if param.group:
        if param.group not in groups:
            groups[param.group] = parser.add_mutually_exclusive_group(required=param.group in groups['__required__'])
        target = groups[param.group]
    kw = {'help': _help_text(param)}
    if param.positional:
        kw['nargs'] = param.nargs
        if param.nargs in ('?', '*'):
            kw['default'] = param.default
        if param.metavar:
            kw['metavar'] = param.metavar
        if param.choices:
            kw['choices'] = param.choices
        target.add_argument(param.dest or param.name.replace('-', '_'), **{k: v for k, v in kw.items() if v is not None
                                                                         or k == 'default'})
        return
    if param.dest:
        kw['dest'] = param.dest
    if param.type == 'bool':
        kw['action'] = 'store_true'
    else:
        if param.repeat:
            kw['action'] = 'append'
        if param.type == 'list':
            kw['nargs'] = param.nargs or '*'
        if _type(param):
            kw['type'] = _type(param)
        if param.choices and param.type not in ('tier',):
            kw['choices'] = param.choices
        if param.metavar:
            kw['metavar'] = param.metavar
        kw['default'] = list(param.default) if isinstance(param.default, (list, tuple)) else param.default
        if param.required:
            kw['required'] = True
    target.add_argument(param.name, **kw)


# ---- help layout: one width for everything, from the terminal ------------------------------------------------

NARROW = 80          # below this, a listing puts each summary under its name


def width():
    """The terminal's columns (COLUMNS wins), 80 when piped, never below 40; no upper cap."""
    return max(40, shutil.get_terminal_size((80, 24)).columns)


def _lines(text, cols, indent='', hang=None):
    """One paragraph filled to `cols`, continuation lines indented by `hang` (default: `indent`). Words never split at
    hyphens; a word longer than a whole line (a long path) breaks after a '/' where it can, else where it must."""
    hang = indent if hang is None else hang
    text = re.sub(r' (?=[^\w\s]{1,3}(?: |$))', '\0', text)       # a lone '.' or '|' stays with the word before it
    lines = textwrap.wrap(text, cols, initial_indent=indent, subsequent_indent=hang, break_on_hyphens=False,
                          break_long_words=False)
    out = []
    for line in lines:
        while len(line) > cols:
            lead = len(line) - len(line.lstrip(' '))
            cuts = [i + 1 for i, ch in enumerate(line[:cols]) if ch == '/' and i > lead and re.search(r'\w', line[i:])]
            cut = cuts[-1] if cuts else cols
            out.append(line[:cut])
            line = hang + line[cut:]
        out.append(line)
    return [line.replace('\0', ' ') for line in out]


def _wrap(text, indent='', hang=None, cols=None):
    return '\n'.join(_lines(text, cols or width(), indent, hang)) or indent.rstrip()


def rows(pairs, indent=2, cols=None):
    """Name/summary pairs: two columns when wide, the summary under its name when narrow or when a name is longer
    than its column. Summaries wrap with their continuation lines indented."""
    cols = cols or width()
    pad = ' ' * indent
    if cols < NARROW:
        return '\n'.join(_wrap(name, pad, pad + '  ', cols) + ('\n' + _wrap(what, pad + '    ', cols=cols) if what else '')
                         for name, what in pairs)
    col = min(max(len(n) for n, _ in pairs), cols // 2 - indent - 2)
    under = ' ' * (indent + col + 2)
    lines = []
    for name, what in pairs:
        if len(name) > col:
            lines += [_wrap(name, pad, pad + '  ', cols), _wrap(what, under, cols=cols)]
        else:
            lines.append(_wrap(what, f'{pad}{name:<{col}}  ', under, cols=cols))
    return '\n'.join(lines)


class Help(argparse.RawDescriptionHelpFormatter):
    """argparse's layout at our width: option help under the option when narrow, and no splitting at hyphens
    (so ~/.cache/crane-runs or --allow-dirty stays whole). Descriptions and epilogs arrive already filled."""

    def __init__(self, prog, **kw):
        cols = width()
        kw.setdefault('width', cols)
        kw.setdefault('max_help_position', 30 if cols >= NARROW else 6)
        super().__init__(prog, **kw)

    def _split_lines(self, text, cols):
        return _lines(self._whitespace_matcher.sub(' ', text).strip(), cols)

    def _format_usage(self, usage, actions, groups, prefix):
        text = super()._format_usage(usage, actions, groups, prefix)
        if all(len(line) <= self._width for line in text.splitlines()):
            return text
        # argparse leaves a given usage unwrapped and lets a long group overflow its hanging indent: refill it,
        # keeping each [...] / (...) group on one line
        flat, depth = [], 0
        for ch in ' '.join(re.sub(r'\x1b\[[0-9;]*m', '', text).split()):         # colour off when refilled
            depth += (ch in '[({') - (ch in '])}')
            flat.append('\0' if ch == ' ' and depth > 0 else ch)
        flat = ''.join(flat)
        head = len(f'usage: {self._prog} ')
        fits = head <= self._width // 3 and head + max(map(len, flat.split())) <= self._width
        return _wrap(flat, hang=' ' * (head if fits else 4), cols=self._width).replace('\0', ' ') + '\n\n'


def _top():
    return '\n'.join([_wrap(TOP), '', 'Words you will meet:', rows(GLOSSARY)])


def _top_epilog():
    return '\n'.join(['examples:', rows(EXAMPLES), '', _wrap(EXIT_CODES)])


def _description(command):
    parts = [command.summary]
    if command.today:
        parts.append(f'not yet available; today use {command.today}')
    if command.about:
        parts.append(f"what you'll see: {command.about}")
    if command.notes:
        parts.append(command.notes)
    return '\n\n'.join(_wrap(p) for p in parts)


def _example(command):
    return _wrap(command, '  ', '      ')


def _epilog(command):
    lines = ['example:' if len(command.examples) == 1 else 'examples:', *(_example(e) for e in command.examples)]
    tech = [_wrap(command.details, '  ')] if command.details else []
    if command.raw:
        tech.append(_wrap(f'raw: {command.raw}', '  ', '      '))
    if command.json:
        tech.append(_wrap(f'--json schema: {command.json}', '  ', '      '))
    if tech:
        lines += ['', 'details:', *tech]
    return '\n'.join(lines)


def _usage(command):
    if not (command.passthrough or command.today):
        return None
    words = ' '.join(command.words)
    shown = ' '.join(f'[{p.name}{"" if p.type == "bool" else " " + (p.metavar or p.name.lstrip("-").upper())}]'
                     if not p.positional else (p.metavar or p.name.upper()) if p.nargs not in ('?', '*')
                     else f'[{p.metavar or p.name.upper()}]' for p in params_of(command))
    return f'crane {words} {shown} [ARGS...]'.replace('  ', ' ')


def _not_yet(command):
    return '(not yet) ' if command.today else ''


def leaf(sub, name, command, aliases=()):
    parser = sub.add_parser(name, aliases=list(aliases), help=_not_yet(command) + first_sentence(command.summary),
                            description=_description(command), epilog=_epilog(command), usage=_usage(command),
                            formatter_class=Help)
    parser.set_defaults(_command=command)
    groups = {'__required__': set(command.groups)}
    for param in params_of(command):      # a passthrough's are shown in --help; its tool parses them
        add_param(parser, param, groups)
    if command.passthrough or command.today:
        parser.add_argument('rest', nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    return parser


def build_parser():
    ap = argparse.ArgumentParser(prog='crane', description=_top(), epilog=_top_epilog(), formatter_class=Help)
    ap.add_argument('--version', action='version', version=_version())
    sub = ap.add_subparsers(dest='noun', metavar='NOUN')
    for noun in reg.NOUNS:
        if not noun.verbs:
            leaf(sub, noun.name, reg.BY_WORDS[(noun.name,)], noun.aliases)
            continue
        np = sub.add_parser(noun.name, aliases=list(noun.aliases), description=_wrap(noun.summary),
                            help=('(not yet) ' if all(c.today for c in noun.verbs) else '') + noun.summary,
                            epilog='examples:\n' + '\n'.join(_example(c.examples[0]) for c in noun.verbs),
                            formatter_class=Help,
                            usage=f'crane {noun.name} {_verbs(noun)} [ARGS...]')
        vs = np.add_subparsers(dest='verb', metavar='VERB', prog=f'crane {noun.name}')
        for command in noun.verbs:
            leaf(vs, command.verb, command)
    return ap


def _verbs(noun):
    listed = f'{{{",".join(c.verb for c in noun.verbs)}}}'
    return listed if len(listed) <= width() - 4 else 'VERB'          # the verbs are listed below it anyway


def _version():
    from crane import __version__, paths
    return f'crane {__version__} ({"dev " + str(paths.ROOT) if paths.IS_CHECKOUT else "release"})'


def _leading_flags(argv):
    flags = set()
    while argv and argv[0] in FLAG_OF:
        flags.add(FLAG_OF[argv.pop(0)])
    return flags


# Nouns that work on the Unity project or the source itself; a release install (a wheel) has neither.
CHECKOUT_ONLY = ('build', 'bench', 'deploy')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    leading = _leading_flags(argv)
    if argv and argv[0] in reg.HIDDEN:
        print(f'crane {argv[0]} is now crane {reg.HIDDEN[argv[0]]}', file=sys.stderr)
        argv[0] = reg.HIDDEN[argv[0]]
    if not argv or argv[0] in ('-h', '--help', '--version'):
        build_parser().parse_args(argv or ['--help'])
        return output.OK
    noun = reg.noun(argv[0])
    if noun is None:
        build_parser().parse_args(argv[:1])          # argparse names the choices, exit 2
        return output.USAGE
    if noun.verbs and (len(argv) < 2 or argv[1] in ('-h', '--help')):
        build_parser().parse_args([argv[0], '--help'])
        return output.OK
    command = reg.find(argv)
    if command is None and noun.owner:               # its tool's own verbs, usage and options-only form
        return reg.handler(noun.owner)(argv[1:])
    if command is None:
        build_parser().parse_args(argv[:2])          # an unknown verb: argparse names the choices, exit 2
        return output.USAGE
    if command.noun in CHECKOUT_ONLY and not paths.IS_CHECKOUT:
        return output.Output().fail(' '.join(command.words), 'needs a source checkout (this is a release install)',
                                    f'git clone {_repo()} && cd {_repo().rsplit("/", 1)[-1]} && ./install.sh',
                                    output.USAGE)
    words = len(command.words)
    rest = argv[words:]
    bad = leading - set(command.flags)
    if bad:
        flag = FLAG_PARAMS[sorted(bad)[0]].name
        return output.Output().usage(' '.join(command.words), f'{flag} is not supported here',
                                     f'crane {" ".join(command.words)} --help')
    if command.passthrough or command.today:
        if rest[:1] in (['-h'], ['--help']):
            build_parser().parse_args([*argv[:words], '--help'])
            return output.OK
        if command.today:
            print(reg.unavailable(command), file=sys.stderr)
            return output.USAGE
        rest += [FLAG_PARAMS[f].name for f in sorted(leading) if FLAG_PARAMS[f].name not in rest]
        return reg.handler(command)([*argv[1:words], *rest])
    args = build_parser().parse_args(argv)
    for flag in leading:
        setattr(args, flag, True)
    for flag in command.flags:
        if not hasattr(args, flag):
            setattr(args, flag, False)
    args.output = output.Output.of(args)
    return reg.handler(command)(args)


# ---- crane help ----------------------------------------------------------------------------------------------

def help_main(args):
    out = args.output
    if args.check or args.write:
        return reg.check(write=args.write, out=out)
    topic = list(args.topic or [])
    if topic:
        command = reg.find(topic)
        noun = reg.noun(topic[0])
        if noun is None or (len(topic) > 1 and command is None):
            return out.usage('help', f'no command {" ".join(topic)!r}', 'crane help')
        shown = [command] if len(topic) > 1 or not noun.verbs else noun.verbs
    else:
        shown = list(reg.COMMANDS)
    if out.doc({'schema': 'crane.help/1', 'commands': [reg.as_dict(c) for c in shown]}):
        return output.OK
    if topic and len(shown) == 1:
        build_parser().parse_args([*shown[0].words, '--help'])
        return output.OK
    print(rows([(c.name, _not_yet(c) + first_sentence(c.summary)) for c in shown]))
    if topic:
        print('examples:')
        for c in shown:
            print(_example(c.examples[0]))
    out.next(f'crane {topic[0]} VERB --help' if topic else 'crane NOUN [VERB] --help')
    return output.OK


if __name__ == '__main__':
    sys.exit(main())
