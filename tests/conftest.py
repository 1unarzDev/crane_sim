import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'fastsim' / 'tests')]   # crane, fastsim, and the toy domain
os.environ['CRANE_RUNNERS'] = os.devnull       # this machine's runners.yaml never leaks into a test
os.environ['CRANE_CONFIG'] = os.devnull        # nor its crane.yaml (team stacks, tests file, host registry)
for _var in ('CRANE_TESTS_FILE', 'CRANE_HOST_REGISTRY'):
    os.environ.pop(_var, None)
os.environ['CRANE_STACKS'] = str(ROOT / 'tests' / 'fixtures' / 'stacks')   # a team's stack: team.yaml
