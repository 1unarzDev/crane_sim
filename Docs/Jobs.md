# Studies as jobs

```sh
crane jobs submit study.yaml --dry-run           # the plan: jobs per stage/arm/block, est per job, compute hours
crane jobs submit study.yaml                     # OUT/<study>/jobs/plan.json, then the runner gets the jobs
crane jobs wait boat01 --timeout 3600            # one bounded wait, then the status table (exit 75 on timeout)
crane monitor boat01 --follow                    # local progress.json + the runner's view, per stage/arm/block
crane jobs fetch boat01                          # rows into OUT/boat01/<stage>/<arm>/<cell>/, sha256-checked
crane jobs cancel boat01                         # every job still queued or running
crane study report study.yaml                    # reads local and fetched cells the same way
```

OUT is `--out`, else `CRANE_STUDIES`, else `~/.cache/crane/studies`. `wait`, `status`, `fetch` and `cancel` take a
study, its OUT dir or its plan file, and go to the runner the plan was submitted to. `crane cluster ...` still works
for one release and means `crane jobs ...`.

An adaptive stage goes after the stage it reads:

```sh
crane jobs submit study.yaml --stage R && crane jobs wait nlc08 && crane jobs fetch nlc08
crane study promote study.yaml --stage C              # writes the promoted spec (top-k of stage R)
crane jobs submit study.promoted.yaml --stage C
```

## Runners

A runner takes the jobs somewhere, runs them and brings the outputs back (`crane/jobs/runner.py` has the protocol:
`ship`, `submit`, `wait`, `status`, `artifacts`, `cancel`). Which one: `--runner NAME`, else `CRANE_RUNNER`, else
`runner:` in `~/.config/crane/runners.yaml` (`CRANE_RUNNERS` moves it), else `local`.

```yaml
runner: box
runners:
  box: {type: ssh, host: box, python: .venv/bin/python}
  pool: {type: some_pkg.runner:Runner, path: ~/some_pkg, project: mine}
```

| Runner | |
|---|---|
| `local` | this computer, from the pinned checkouts as they are, in a detached driver; `parallel` jobs at once (default 1: a job takes every core). Run dirs under `OUT/<study>/jobs/local/<id>/` |
| `ssh` | another computer: ships each pinned repo at its commit (`git archive`, crane_ml only `crane/runtime.sparse`) to `root/src/` there and runs the local runner's driver; fetch pulls the run dirs back. Options `host`, `root`, `python`, `parallel` |
| a plugin | an entry point in the `crane.runners` group, or `type: module:Class` with `path:` |

`--opt KEY=VALUE` passes one option for this submit (or fetch). A runners.yaml `grants: NAME` lets that runner's grant
hook order this machine's `heavy unity|sim` jobs (bin/heavy).

## What a study compiles to

`crane.jobs.compile` is the one study -> crane-job/1 compiler: `crane jobs submit SPEC` and `crane study compile SPEC`
both call `compile_spec(path, ...)`, which gives one job per (cell, seed chunk).

| Field | Value |
|---|---|
| `id` | `<study>.<stage>.<arm>.c<i>.<dedup>`; dedup digests the chunk's unit cache keys, the commit and the spec |
| `kind` | `cpu` (one slot, every core) or `gpu`: the spec's `kind:`, `gpu` for a GPU cell, `--kind` overrides |
| `argv`, `task` | `python3 -m crane_backends.batch --job JSON`; `task` is that JSON: study, stage, arm, block, role, cell, run_cell, cell_dir, seeds, spec_file, commit, dedup, stall_s, touched_held_out, targets |
| `est_seconds` | per-unit estimate x chunk + 30 s, for the whole job |
| `needs` | `os: [linux]`, `tags` (`--tag`, the spec's `pin.tags`), `hosts` (`pin.hosts`), `gpu`, `vram_gb`, `min_cpu` |
| `repos` | `crane_ml` and the spec's own repo, each a local path at its exact HEAD commit |
| `campaign`, `purpose`, `expect`, `order` | from the spec (`--campaign`, `--purpose` override); `order` is the chunk's index in its cell |
| `inputs` | the spec's scenario packs (local files); the runner carries them |

A runner adds its own rules when it submits (a purpose's length, id limits, tags). A unit is one (cell, seed), its key
`UnitCache.key(cell.unit(seed, commit))`, the key `crane study` caches it under. Units already in the study's unit
cache (OUT/<study>/cache) are left out, so a resubmitted plan only carries what is missing, and an identical plan is
`exists`.

**Chunks.** A crane.study spec packs its own jobs (`pack: {unit_s, target_s}`), and a job runs
`crane study run-cell SPEC --cell <its job id> --out DIR`. For any other study the compiler chunks and adds
`--seeds a,b,c`.

**Sizing.** Units per job = 15 min / per-unit estimate, at most 30 min, chunks as even as possible and the same across
arms (paired seeds progress together). The estimate comes from `--est-unit-s`, the cell or study (`est_unit_s`,
`estimate(cell)`), `--est-from bench.json` (bench.fast, one worker) or `--measure` (one seed run locally, never for
T2). A unit over 30 min runs alone (warned), over 240 min is refused; a cell under 5 min is warned.

**Refused (exit 2):** uncommitted changes in the pinned dirs (`--allow-dirty` runs the commit), an uncommitted spec, a
spec outside `crane/runtime.sparse` (remote machines would not have it), a cell or spec naming field data
(`field_corpus_*`, a bag dir such as `bags/`, `rosbag/`, `lake_bags/`, an `.mcap`/`.db3`/`.bag` file) or a pinned
commit tracking any, no time estimate. Derived tables committed under other names pass.

**Held-out.** A held-out cell (its block's or its condition split's role) is left out without `--confirm` (a selection
of only held-out cells is refused). With it, `crane.study.guard` checks here, in git, that the `targets:` file parses
to at least one target and is committed, clean and older than now; a study it cannot read fails closed. Held-out jobs
carry `touched_held_out` and the targets path, commit and sha256; crane-batch runs run-cell with `--confirm
--targets-sha256 SHA`, and the machine checks the file it got against that hash (it may have no git).

## What a job runs

`python3 -m crane_backends.batch --job JSON` (the `crane-batch` worker backend runs the same thing in process) runs
`crane study run-cell SPEC --cell JOB --out DIR [--confirm --targets-sha256 SHA]` with every core, then leaves in
its run dir (`--run-dir`, else `$CRANE_RUN_DIR`):

| File | |
|---|---|
| `progress.json` | `{done, total, failed, rate_per_s, eta_s, phase, updated}`, atomic; the runner heartbeats it every 30 s while a unit runs |
| `cell.json` | study, stage, arm, block, role, cell, seeds, host, job_id, stall_s, commit, touched_held_out |
| `metrics.json` | rows, failed, units, wall_s, units_per_s, touched_held_out, and `<column>.mean` on dev blocks only (`crane.study.guard.shows_means`); at most 1000 finite numbers |
| `failure.json` | reason (`crashed`, `timed out without progress`, `cancelled`), exit, a traceback sample |
| `artifacts/rows/` | the rows and `manifest.json` (`crane.data.manifest/1`, sha256 per file, paths relative); a file over 95 MB fails the job |

With an output root (`out_root` option, `CRANE_OUT_ROOT`, or `/workspace/out` when it exists) the rows go to
`<root>/<study>/<job_id>/` and only `manifest.json` stays under `artifacts/rows/`. stdout gets one progress line and
one `RC-PROGRESS {"done": n, "total": m}` line a minute. A child whose progress does not move for `stall_s`
(max(600, 3 x unit + 120) s) is stopped.

**Signals.** SIGTERM or SIGINT stop the child's whole process group (exit 143). SIGUSR1 lets the current unit finish
(at most 60 s), then stops the group and exits 75 (a release, not a failure). If the runner itself dies (kill -9, a
lost lease), a watchdog in its own session stops the group, so no all-cores child outlives its job.

## Fetch and monitor

`crane jobs fetch` asks the plan's runner for each job's files (`Runner.artifacts`). Each job lands in
`<cell>/parts/<job_id>/`; the cell's `manifest.json` lists every part's files, so `read_rows(cell_dir)` returns them
all.

`crane monitor` reads every `progress.json` under OUT with its `cell.json`, `failure.json` and `metrics.json`, plus the
runner's view of the plan's jobs. Interim means appear for dev blocks only; held-out, check, train, calib and role-less
blocks show progress only (a failure's traceback line for dev and check only), and a held-out block that has started
is flagged `touched_held_out`. A `progress.json` older than 180 s (or the job's `stall_s`) means its runner is gone,
and the job shows as stalled.
