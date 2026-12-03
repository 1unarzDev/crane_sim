"""Help layout: every help page fits the terminal (COLUMNS; 80 when piped), with nothing orphaned."""

import os
import re
import subprocess
import sys

import pytest

from crane import cli, commands as reg, paths

PAGES = [[], ['help'], *([n.name] for n in reg.NOUNS if n.verbs), *(list(c.words) for c in reg.COMMANDS)]


@pytest.mark.parametrize('cols', [40, 60, 100, 200, None], ids=['40', '60', '100', '200', 'piped'])
def test_every_help_page_fits_the_width(cols, capsys, monkeypatch):
    if cols is None:                         # piped: no COLUMNS, not a terminal
        env = {k: v for k, v in os.environ.items() if k not in ('COLUMNS', 'PYTHONPATH')}
        texts = [subprocess.run([sys.executable, '-m', 'crane', *a], cwd=paths.ROOT, env=env, capture_output=True,
                                text=True, timeout=60).stdout for a in (['--help'], ['help'], ['run', '--help'])]
        cols = 80
    else:
        monkeypatch.setenv('COLUMNS', str(cols))
        texts = []
        for words in PAGES:
            try:
                cli.main(words if words == ['help'] else [*words, '--help'])
            except SystemExit:
                pass
            texts.append(capsys.readouterr().out)
    for text in texts:
        assert text.strip()
        for line in text.splitlines():
            assert len(line) <= cols, f'{len(line)} > {cols}: {line!r}'
            assert not re.match(r'\s*([,;)\]}]|[.:]+$)', line), f'orphaned punctuation: {line!r}'
    listing = texts[1].splitlines()           # crane help: two columns when wide, the summary under the name if not
    run = next(i for i, line in enumerate(listing) if line.startswith('  crane run'))
    assert (listing[run] == '  crane run') == (cols < cli.NARROW)
