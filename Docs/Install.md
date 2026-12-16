# Installing crane

To run the sim and nothing else, install the release. It needs no clone and no Unity:

```sh
curl -fsSL https://github.com/1unarzDev/crane_sim/releases/download/v0.3.6/install.sh | bash -s -- --release --version 0.3.6
```

On Windows (PowerShell):

```powershell
$env:CRANE_VERSION='0.3.6'; irm https://github.com/1unarzDev/crane_sim/releases/download/v0.3.6/install.ps1 | iex
```

Change the version in both places for another release; without `--version` (or `CRANE_VERSION`) it takes the
latest. Linux needs `curl` and `zstd` (`sudo apt install curl zstd`).

That installs the release wheel (sha256 checked) as a uv tool, the player for this OS, a **CRANE sim** desktop
entry that opens the sim window, and the install record `~/.local/share/crane/install.json` (kind, version,
player, components and the tools they found). `crane update` and `crane doctor` read the record; doctor names
any tool your components need and this machine lacks, with its fix (`config/tools.yaml`). Last it pulls the Docker
images `crane sim up` needs (`crane images pull`; `--no-images` skips): the bridge, and the team's image when the
team's checkout (e.g. astro_dock) is already here. Docker is only needed for the ROS side; without it the step
says so and the install goes on. Rerunning the one-liner on a machine that has crane updates it in place. Cluster-managed installs (`/opt/crane_ml`) are never touched. The commands that need the Unity
project (`crane build`, `bench`, `deploy`) say so.

## A checkout and a release on one machine
Both can be installed at once. `crane` is the link `~/.local/bin/crane`, and only an explicit step moves it:

| You run | The release | `crane` runs |
| --- | --- | --- |
| the release one-liner, no crane yet (or a release) | installed in `~/.local/share/crane/bin` | the release |
| the release one-liner, a checkout is `crane` | installed beside it | still the checkout |
| the release one-liner with `--switch` | installed | the release |
| `./install.sh` in a checkout | stays installed | that checkout |

So trying the student install on a dev machine never swaps your checkout out from under you. `crane --version`
says which one ran (`crane 0.3.2 (dev ~/crane_sim)` or `(release)`), and `crane doctor`'s install row lists both
and which one is on PATH; run from the other one, it warns and says how to switch. The record lists every install
(`installs:` in `install.json`), and the active one points `~/.local/share/crane/root` at its files: host tools
such as astro call `crane` on PATH and read crane's `help.yaml` there, so nothing depends on where a checkout
lives. Both installs share the player store; installing a release makes its player current (the previous one is
kept as `prev`). `--adopt` records a crane already there without installing anything.

To develop crane, use a checkout:

```sh
./install.sh                                    # a terminal: core, then the wizard (crane setup) asks the rest
./install.sh --yes --components core,fast,player
crane setup --yes --components core,fast,player --domains boat
crane update                                    # later: the code and the player from the latest release
crane deploy HOST --player                      # another machine, over ssh
crane doctor
```

## The GPU's Vulkan driver
The player renders through Vulkan only. A GPU without its vendor's Vulkan driver fails at start with a Vulkan
error; integrated Intel and AMD GPUs get theirs from Mesa, which many desktop installs leave out. On Linux both
install modes check every GPU in the computer (`python -m crane.gpu`) and install what is missing through the
package manager, asking first (`--yes`: without asking; `--no-gpu-driver`: skip):

| distribution | Intel | AMD |
|---|---|---|
| Arch | `vulkan-intel` | `vulkan-radeon` |
| Debian, Ubuntu, Fedora | `mesa-vulkan-drivers` | `mesa-vulkan-drivers` |
| openSUSE | `libvulkan_intel` | `libvulkan_radeon` |

NVIDIA's Vulkan driver comes with NVIDIA's own driver. On Windows, install.ps1 warns when `vulkan-1.dll` is missing:
install the current driver from Intel, AMD or NVIDIA. `crane doctor`'s vulkan row shows the same check.

## install.sh
It installs from a checkout, else the checkout the install record names, else `~/crane_ml` when it is one (the
name before crane_sim), else it clones one into `--dir` (default `~/crane_sim`). It needs no sudo except for the
GPU's Vulkan driver, is safe to rerun
and prints every step before running it; `--dry-run` only prints the steps.

- **The venv.** uv, a Python 3.12 venv at `<repo>/.venv`, crane installed editable with the chosen extras, and
  `~/.local/bin/crane` pointing at it (a release stays installed beside it).
- **Components.**
  - `core` (numpy, pyyaml) is always installed.
  - The extras: `fast` (numba), `gpu` (jax[cuda12]), `view` (PySide6, pyqtgraph), `field` (mcap), `data`
    (pyarrow), `setup` (rich, questionary).
  - `player` is the release's T2 player (see below). With no release yet, install.sh says how to get one.
- **The wizard.** On a terminal, with neither `--yes` nor `--components`, install.sh installs core and `setup`,
  then hands over to `crane setup`.
- **Rented boxes.** They run `install.sh --yes --no-clone --components core` as root on python:3.12-slim.

## crane setup
The wizard runs in four steps:

1. **Detect.** The OS, cores, memory, disk, GPU and driver, docker, the team stacks on the stack path, the Unity editor and the display.
2. **Choose.** Components and domains (`config/domains/*.yaml`), with their sizes and time estimates. The defaults
   follow the machine: `fast` on 4+ cores, `gpu` with an NVIDIA driver, `view` with a display, and `player` and
   `stack` with a team stack on the stack path (`Docs/Sim.md`).
3. **Install.** The extras go through `install.sh --yes --no-clone --components ...`, and the player through
   `crane update --player-only`.
4. **Check.** `astro` checks each domain's T2 host tooling, read-only: its checkout, its vessel profile, a sim
   backend of `bin/crane sim` and crane's help.yaml. setup never builds astro images or workspaces. It then saves
   the choices to `~/.config/crane/setup.json`, gives the machine a default sim when it has none (the chosen
   domain's everyday one, in a window when there is no xvfb-run; `crane sim use SIM` changes it) and runs `crane doctor`.

Ways to run it:
- `--yes` asks nothing.
- `--dry-run` stops after the plan.
- `--json` gives the machine, the plan and the results as one document.
- With rich and questionary installed it uses them; without, it uses plain prompts.

## The player store
`~/.local/share/crane/player/<commit12>/` holds one dir per player, plus `current` and `prev` links. Any other
player is pruned on each install.

- **Who installs it.** `crane update`, `crane deploy --player`, install.sh's `player` and the sim image all
  install through `crane update --tarball`.
- **Checks.** Each tarball is checked by sha256 before it is unpacked. An install that would leave less than
  1 GB free refuses.
- **Who uses it.** `crane sim up` and `crane doctor` look for the player in this order: `CRANE_PLAYER`, then
  `Builds/CRANE-Worker`, then the phase-1 link, then `current`.

## crane update
- **In a git checkout:** `git fetch` then `git merge --ff-only @{u}` (or the tag `vX.Y.Z` with `--version`), then
  the release player.
- **In an install without a checkout:** the release wheel, installed into crane's venv, then the player.
- **Flags:**
  - `--player-only` or `--no-player` limits it to one part.
  - `--dry-run` prints the steps.
  - `CRANE_RELEASES` points at another release base: a URL, or a local dir laid out like GitHub's
    `latest/download/` and `download/vX.Y.Z/`.
- **Exit codes:** 1 when a file fails its sha256 check, 2 when the disk is short.

## crane deploy HOST
```sh
crane deploy HOST --dry-run              # probe: free disk, checkout, player, python; then the plan
crane deploy HOST --player                         # this checkout's commit, a core .venv, the player
crane deploy HOST --components core,fast --ref main
```
On HOST it touches only `~/crane_ml`, `~/.local/bin/crane` and the player store. It runs these steps:

1. **Code.** REF is `--ref` (default `HEAD`, this checkout's commit). A host with a git checkout fetches that commit
   from this machine and fast-forwards (`git fetch ssh://THISHOST/REPO COMMIT && git merge --ff-only FETCH_HEAD`;
   `--from URL` or `CRANE_DEPLOY_FROM` changes the source). A host without one gets REF's tracked files by rsync,
   without the Unity project, into an empty `~/crane_ml` or an earlier deploy's.
2. **Venv.** `install.sh --yes --no-clone --components LIST` runs there (uv, Python 3.12, `~/crane_ml/.venv`) when
   HOST has no `.venv` or `--components` is given. `--no-venv` skips it.
3. **Player.** The tarball goes over with `rsync --partial`, so a cut transfer resumes. HOST checks its sha256 and
   installs it with current + prev. The tarball is `--tarball`, else the newest `Builds/crane-player-*.tar.*` (a
   `warn` row when it was built from another commit than the code), else the release's.
4. **Doctor.** `bin/crane doctor --json` runs on HOST and its table is printed here.

It refuses (exit 2) when HOST has less free space than the player, unpacked, plus 1 GB, and when `~/crane_ml` there
is neither a crane checkout nor an earlier deploy. `local:DIR` deploys into
DIR as the home, with no ssh; the tests use it.
