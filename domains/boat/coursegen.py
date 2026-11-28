"""The boat's course files, from crane's course config (config/courses/<family>.yaml) through crane.course.

    python3 domains/boat/coursegen.py FROM:TO DIR     # seeds FROM..TO-1 that DIR lacks (fastsim's scenarios.generate)
    python3 domains/boat/coursegen.py --check         # exit 0 when this host can generate (else says what it needs)
    truth('roboboat_2026', 3, ['entry_gates.cc=2.4'], 'course_truth.json')   # one seed (crane sim up --tier T1)

Every tier's files at once: crane course gen config/courses/roboboat_2026.yaml.
"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from crane import course  # noqa: E402

FAMILY = 'roboboat_2026'
available, build, truth = course.available, course.build, course.truth


def generate(seeds_from, seeds_to, folder):
    course.generate(FAMILY, list(range(seeds_from, seeds_to)), folder, keep=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        if not available():
            print('coursegen needs dotnet + the Unity editor')
        sys.exit(0 if available() else 1)
    lo, _, hi = sys.argv[1].partition(':')
    generate(int(lo), int(hi), sys.argv[2])
