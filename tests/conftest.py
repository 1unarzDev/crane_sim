import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'fastsim' / 'tests')]   # crane, fastsim, and the toy domain
os.environ['CRANE_RUNNERS'] = os.devnull       # this machine's runners.yaml never leaks into a test
