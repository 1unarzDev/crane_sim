"""Bundle the files crane reads at run time (crane/paths.py BUNDLE) into the wheel as crane/_root/, in the checkout's
layout, so `uv tool install crane-*.whl` runs `crane sim up` with no clone. pyproject.toml holds everything else."""

import runpy
import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

HERE = Path(__file__).resolve().parent


class BuildWithBundle(build_py):
    def run(self):
        super().run()
        dest = Path(self.build_lib) / 'crane' / '_root'
        shutil.rmtree(dest, ignore_errors=True)
        ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
        for rel in runpy.run_path(str(HERE / 'crane' / 'paths.py'))['BUNDLE']:
            src, out = HERE / rel, dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, out, ignore=ignore)
            else:
                shutil.copy2(src, out)


setup(cmdclass={'build_py': BuildWithBundle})
