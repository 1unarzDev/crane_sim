"""crane's worker backends: one job's runs on a job platform's worker (prepare, run(seed), metrics, artifacts).

    fastsim          crane_backends.fastsim:ClusterBackend    the fast-sim core per seed (CPU)
    unity            crane_backends.unity:ClusterBackend      a crane player's benchmark per seed (GPU)
    theater-render   crane_backends.theater:ClusterBackend    ghost-theater video chunks (GPU, ffmpeg)
    crane-command    crane_backends.command:ClusterBackend    a configured argv per seed, metrics.json (CPU)
    crane-batch      crane_backends.batch:ClusterBackend      one study cell x seed chunk on every core (crane study run-cell)

A platform's worker names them by ``module:Class`` with this checkout on its path; the platform registers any short
names itself (crane does not). They import ``fastsim`` and ``theater`` from the crane root, and some import the
platform's own ``crane_cluster`` package, which its worker provides.
"""


def find_platform():
    """Puts the platform's crane_cluster on sys.path for the tests and tools run from crane: RESEARCH_CLUSTER (a
    checkout), or a worker's installed lib (XDG data crane-cluster/lib). Returns the folder or None."""
    import os
    import sys
    from pathlib import Path
    data = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share'))
    for d in (os.environ.get('RESEARCH_CLUSTER'), data / 'crane-cluster' / 'lib',
              Path(os.environ.get('LOCALAPPDATA', '')) / 'crane-cluster' / 'lib'):
        if d and (Path(d) / 'crane_cluster' / '__init__.py').is_file():
            if str(d) not in sys.path:
                sys.path.append(str(d))
            return str(d)
    return None
