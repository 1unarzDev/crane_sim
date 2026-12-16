#!/usr/bin/env bash
# Install crane: the repo, uv, a Python 3.12 venv at <repo>/.venv with crane and its extras, and ~/.local/bin/crane.
#
#   ./install.sh                     # on a terminal: core and the wizard's extra, then `crane setup` asks the rest
#   ./install.sh [--yes] [--dir D] [--components core,fast,gpu,view,field,data,setup,player] [--domains boat,...]
#                [--no-clone] [--dry-run]
#   ./install.sh --release [--version V] [--switch] [--adopt | --bin DIR] [--no-desktop] [--no-gpu-driver] [--no-images] [--yes] [--dry-run]
#   curl -fsSL https://github.com/1unarzDev/crane_sim/releases/download/vX.Y.Z/install.sh | bash -s -- --release --version X.Y.Z --yes
#
# --release installs what a member needs and nothing else: the release wheel (sha256 checked) as a uv tool, the
# release player (crane update --player-only), a desktop entry that opens the sim window, and the install record
# (~/.local/share/crane/install.json), and the Docker images crane sim up needs (crane images pull). No clone, no
# Unity, no dev extras.
#
# A checkout and a release live side by side. The release goes into ~/.local/share/crane/bin; `crane` is the
# link ~/.local/bin/crane (--bin DIR: DIR/crane), and only an explicit step moves it: installing a checkout (this
# script run from it, or with --dir) points it at that checkout, and --release points it at the release only when
# there is no crane there yet or it is a release already, else with --switch. So a developer who tries the release
# keeps running their checkout until they ask; crane doctor names both and which one `crane` runs. --adopt records
# a crane already there (a checkout or a cluster install) as it is and installs nothing.
#
# From a checkout it installs that checkout; otherwise the checkout the install record names, else ~/crane_ml when
# it is one (its name before crane_sim), else it clones (or updates) the repo into --dir (default ~/crane_sim).
# Idempotent, prints every step before it runs it. --dry-run prints them only. sudo only for the GPU's Vulkan
# driver (crane/gpu.py): the player renders through Vulkan, and an integrated Intel or AMD GPU often lacks Mesa's
# (vulkan-intel, mesa-vulkan-drivers); asked first on a terminal (--yes: not asked), --no-gpu-driver skips it.
# Components: core (numpy, pyyaml; always), fast (numba), gpu (jax CUDA 12), view (PySide6, pyqtgraph),
# field (mcap), data (pyarrow, for parquet), setup (rich, questionary), player (the release T2 player, sha256
# checked, into ~/.local/share/crane/player through `crane update --player-only`; without a release yet it says
# how to get one). A terminal run without --yes or --components installs core and setup, then hands over to
# `crane setup` (the wizard: components, domains, sizes, the player, crane doctor).
set -euo pipefail
# All of it in one function run on the last line, so a download cut short runs nothing.
main() {

yes=0 dir='' components=core domains='' clone=1 dry=0 given=0 player=0
release=0 version='' adopt=0 bindir='' desktop=1 images=1 switch=0 gpudrv=1
here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
[ -f "$here/pyproject.toml" ] || [ -f "$here/config/release.yaml" ] || here=''   # piped: no checkout
# Where crane is published: CRANE_REPO_URL, else config/release.yaml beside this script (a checkout), else crane_sim
# (piped from curl there is no checkout). CRANE_RELEASES overrides the releases (default REPO/releases).
published=''
[ -n "$here" ] && [ -f "$here/config/release.yaml" ] && published=$(sed -n 's/^repo: *//p' "$here/config/release.yaml")
REPO_URL=${CRANE_REPO_URL:-${published:-https://github.com/1unarzDev/crane_sim}}
REPO_URL=${REPO_URL%.git}
RELEASES=${CRANE_RELEASES:-${REPO_URL:+$REPO_URL/releases}}
need_repo() { [ -n "$REPO_URL" ] || die "no crane repo to $1: set CRANE_REPO_URL=https://github.com/OWNER/REPO (config/release.yaml's repo)"; }

say() { printf 'install: %s\n' "$*"; }
die() { printf 'install: %s\n' "$*" >&2; exit 2; }
run() { printf '+ %s\n' "$*"; [ "$dry" = 1 ] || "$@"; }
usage() { sed -n '2,/^set -euo/{/^set -euo/d;s/^# \{0,1\}//p}' "$0"; }

while [ $# -gt 0 ]; do
  case $1 in
    --yes|-y) yes=1; shift ;;
    --dir) dir=$2; shift 2 ;;
    --components) components=$2; given=1; shift 2 ;;
    --domains) domains=$2; shift 2 ;;
    --no-clone) clone=0; shift ;;
    --dry-run) dry=1; shift ;;
    --release) release=1; shift ;;
    --no-gpu-driver) gpudrv=0; shift ;;
    --version) version=${2#v}; shift 2 ;;
    --adopt) adopt=1; shift ;;
    --switch) switch=1; shift ;;
    --bin) bindir=$2; shift 2 ;;
    --no-desktop) desktop=0; shift ;;
    --no-images) images=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option $1 (install.sh --help)" ;;
  esac
done

find_uv() {
  bin="$HOME/.local/bin"
  uv=$(command -v uv || true)
  [ -z "$uv" ] && [ -x "$bin/uv" ] && uv="$bin/uv"
  if [ -z "$uv" ]; then
    if command -v curl >/dev/null; then
      run sh -c "curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR='$bin' UV_NO_MODIFY_PATH=1 sh"
    elif command -v wget >/dev/null; then
      run sh -c "wget -qO- https://astral.sh/uv/install.sh | env UV_INSTALL_DIR='$bin' UV_NO_MODIFY_PATH=1 sh"
    else
      run python3 -m pip install --user --quiet --disable-pip-version-check --root-user-action=ignore uv
    fi
    uv="$bin/uv"
  else
    say "uv: $uv"
  fi
}

data=$HOME/.local/share/crane
relbin=$data/bin                                   # the release's crane (uv tool's bin), whatever `crane` runs
# The kind of a crane: dev (a checkout's venv), release (a uv tool), cluster (/opt/crane_ml, its updater owns it),
# none (nothing there), else other.
kind_of() {
  [ -e "$1" ] || { echo none; return; }
  local real; real=$(readlink -f "$1" 2>/dev/null || echo "$1")
  case $real in
    /opt/crane_ml/*|/opt/crane-venv/*) echo cluster ;;
    */.venv/bin/crane) [ -f "${real%/.venv/bin/crane}/pyproject.toml" ] && echo dev || echo other ;;
    */uv/tools/crane/bin/crane|"$(readlink -f "$relbin")"/*) echo release ;;
    *) echo other ;;
  esac
}
# The python beside a crane (its venv's); records go through it.
py_of() { echo "$(dirname "$(readlink -f "$1")")/python"; }
# The GPU's Vulkan driver, through crane's python PY (crane/gpu.py); never fails the install.
gpu_driver() {
  [ "$gpudrv" = 1 ] && [ "$(uname -s)" = Linux ] || return 0
  if [ "$dry" = 1 ]; then printf '+ %s -I -m crane.gpu --install\n' "$1"; return 0; fi
  "$1" -I -m crane.gpu --install $([ "$yes" = 1 ] && echo --yes) || say "could not check the GPU's Vulkan driver (crane doctor shows it)"
}

if [ "$release" = 1 ]; then
  [ "$dry" = 1 ] || command -v curl >/dev/null || die "curl is needed to fetch the release"
  [ "$dry" = 1 ] || command -v zstd >/dev/null || die "zstd is needed to unpack the player (e.g. sudo apt install zstd)"
  record=$data/install.json
  bindir=${bindir:-$HOME/.local/bin}
  link=$bindir/crane
  existing=$link
  [ -e "$existing" ] || existing=$(command -v crane || echo "$link")
  kind=$(kind_of "$existing")
  if [ "$adopt" = 1 ]; then
    case $kind in dev|cluster|release) ;; *) die "no checkout or cluster crane at $existing to adopt" ;; esac
    run "$existing" --version
    run "$(py_of "$existing")" -I -m crane.install record --kind "$kind" --components core
    say "adopted $existing ($kind) as it is"; exit 0
  fi
  # Who `crane` is afterwards: the release when nothing (or a release) is there, or --switch; else what is there.
  take=0
  case $kind in none|release) take=1 ;; esac
  [ "$switch" = 1 ] && take=1
  if [ "$take" = 0 ]; then
    say "crane is the $kind install at $(readlink -f "$existing"); it stays so (--switch makes crane the release)"
    [ "$kind" = cluster ] && say "a cluster-managed install: its own updater keeps it current"
  elif [ "$kind" = dev ] || [ "$kind" = other ] || [ "$kind" = cluster ]; then
    say "--switch: crane becomes the release (the $kind install at $(readlink -f "$existing") stays as it is)"
  fi
  [ -n "$RELEASES" ] || need_repo "install a release from"
  find_uv
  base=${RELEASES%/}
  case $base in *://*) ;; *) base="file://$(cd "$base" && pwd)" ;; esac
  if [ -n "$version" ]; then url="$base/download/v$version"; else url="$base/latest/download"; fi
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  say "plan: the release wheel from $url, uv tool crane in $relbin$([ "$take" = 1 ] && echo " (crane: $link)"), the player, the install record"
  [ "$images" = 1 ] && say "plan: the Docker images crane sim up needs (crane images pull; --no-images skips)"
  [ "$desktop" = 1 ] && [ "$(uname -s)" = Linux ] && say "plan: a desktop entry (CRANE sim) that opens the sim window"
  if [ "$yes" = 0 ] && [ "$dry" = 0 ] && [ -r /dev/tty ] && [ -t 1 ]; then
    read -r -p "install: go ahead? [Y/n] " answer </dev/tty || answer=n
    case $answer in ''|y|Y|yes) ;; *) die "stopped" ;; esac
  fi
  [ "$dry" = 1 ] && { printf '+ curl %s/release.json, the wheel it names, sha256 checked\n+ uv tool install crane\n' "$url"; exit 0; }
  curl -fsSL "$url/release.json" -o "$tmp/release.json" || die "no release at $url/release.json"
  read -r wheel sha < <("$uv" run --quiet --no-project --python 3.12 python -c \
    'import json,sys; w=json.load(open(sys.argv[1])).get("wheel") or {}; print(w.get("name",""), w.get("sha256",""))' \
    "$tmp/release.json")
  [ -n "$wheel" ] || die "the release at $url has no wheel"
  curl -fsSL "$url/$wheel" -o "$tmp/$wheel" || die "cannot fetch $url/$wheel"
  got=$( (sha256sum "$tmp/$wheel" 2>/dev/null || shasum -a 256 "$tmp/$wheel") | cut -d' ' -f1)
  [ "$got" = "$sha" ] || die "$wheel has sha256 ${got:0:12}, the release says ${sha:0:12}"
  # A release from before side-by-side installs linked ~/.local/bin/crane itself: uv drops that link now.
  before=$(readlink "$link" 2>/dev/null || true)
  run env UV_TOOL_BIN_DIR="$relbin" "$uv" tool install --quiet --force --python 3.12 "$tmp/$wheel"
  # uv removes the bin links an earlier release install made; put back a crane that was not ours to move.
  if [ "$take" = 0 ] && [ -n "$before" ] && [ ! -e "$link" ]; then run ln -sfn "$before" "$link"; fi
  crane="$relbin/crane"
  "$crane" --version
  py=$(py_of "$crane")
  gpu_driver "$py"
  run "$crane" update --player-only ${version:+--version "$version"}
  # the Docker images crane sim up needs (the bridge, and the team stack's when its checkout is here)
  if [ "$images" = 1 ]; then run "$crane" images pull || say "an image did not pull: crane images pull (again); crane doctor shows it"; fi
  if [ "$take" = 1 ]; then
    run mkdir -p "$bindir"
    run ln -sfn "$crane" "$link"
    run "$py" -I -m crane.install record --kind release --components core,player
  else
    # the crane that stays (a checkout from before side-by-side installs has no entry yet), then the release beside it
    [ "$kind" = dev ] && run "$py" -I -m crane.install record --kind dev --crane "$(readlink -f "$existing")"
    run "$py" -I -m crane.install record --kind release --components core,player --inactive
  fi
  if [ "$desktop" = 1 ] && [ "$(uname -s)" = Linux ]; then run "$py" -I -m crane.install desktop; fi
  case ":$PATH:" in *":$bindir:"*) ;; *) say "add $bindir to PATH (e.g. in ~/.bashrc: export PATH=\"$bindir:\$PATH\")" ;; esac
  if [ "$take" = 1 ]; then
    say "done: crane is the release. Next: crane doctor, then crane sim up"
  else
    say "done: the release is $crane; crane is still the $kind install (--switch to change that)"
  fi
  exit 0
fi

extras=()
IFS=, read -ra wanted <<<"$components"
for c in "${wanted[@]}"; do
  case $c in
    core|'') ;;
    fast|gpu|view|field|data|setup|all) extras+=("$c") ;;
    player) player=1 ;;
    *) die "unknown component $c (core, fast, gpu, view, field, data, setup, player)" ;;
  esac
done

# A terminal run that names no components: core plus the wizard's extra, then crane setup asks for the rest.
wizard=0
if [ "$yes" = 0 ] && [ "$given" = 0 ] && [ "$dry" = 0 ] && [ -r /dev/tty ] && [ -t 1 ]; then
  wizard=1 extras=(setup)
fi

# 1. the repo: this checkout, or --dir (cloned or updated)
if [ -z "$dir" ] && [ -n "$here" ] && [ -f "$here/pyproject.toml" ] && [ -d "$here/crane" ]; then
  repo=$here
  say "repo: this checkout, $repo"
else
  # --dir, else the checkout the install record names, else ~/crane_ml (the name before crane_sim), else ~/crane_sim
  repo=$dir
  if [ -z "$repo" ]; then
    known=$(sed -n '/"installs"/,$p' "$data/install.json" 2>/dev/null | sed -n '/"dev"/,/}/s/.*"root": *"\([^"]*\)".*/\1/p' | head -1)
    for d in "$known" "$HOME/crane_ml"; do
      [ -n "$d" ] && [ -f "$d/pyproject.toml" ] && [ -d "$d/crane" ] && { repo=$d; break; }
    done
    repo=${repo:-$HOME/crane_sim}
  fi
  if [ -d "$repo/.git" ]; then
    if [ "$clone" = 1 ]; then run git -C "$repo" pull --ff-only; else say "repo: $repo (--no-clone: not updated)"; fi
  elif [ "$clone" = 1 ]; then
    need_repo clone
    command -v git >/dev/null || die "git is needed to clone $REPO_URL"
    run git clone --depth 1 "$REPO_URL" "$repo"
  elif [ -f "$repo/pyproject.toml" ] && [ -d "$repo/crane" ]; then
    say "repo: $repo (--no-clone, not a git checkout)"
  else
    die "no crane checkout at $repo and --no-clone given"
  fi
fi

spec="$repo"
[ ${#extras[@]} -gt 0 ] && spec="$repo[$(IFS=,; echo "${extras[*]}")]"
say "plan: uv, $repo/.venv (Python 3.12), crane${extras:+ [${extras[*]}]}, ~/.local/bin/crane"
[ "$player" = 1 ] && say "plan: the release T2 player (crane update --player-only)"
[ "$wizard" = 1 ] && say "plan: then crane setup (the wizard) for the other components, the domains and the player"
[ -n "$domains" ] && [ "$wizard" = 0 ] && say "domains: $domains (crane setup --yes --domains $domains records them)"
if [ "$wizard" = 0 ] && [ "$yes" = 0 ] && [ "$dry" = 0 ] && [ -r /dev/tty ] && [ -t 1 ]; then
  read -r -p "install: go ahead? [Y/n] " answer </dev/tty || answer=n
  case $answer in ''|y|Y|yes) ;; *) die "stopped" ;; esac
fi

# 2. uv: on PATH, in ~/.local/bin, else its installer (curl or wget), else pip --user
find_uv

# 3. the venv and crane (editable, so the checkout is what runs, and the cluster finds its backends)
venv="$repo/.venv"
if [ -x "$venv/bin/python" ] && "$venv/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' 2>/dev/null; then
  say "venv: $venv (Python 3.12)"
else
  run "$uv" venv --quiet --python 3.12 --clear "$venv"     # absent, or not 3.12
fi
run "$uv" pip install --quiet --python "$venv/bin/python" -e "$spec"

# 4. the command: crane is this checkout now (a release beside it stays installed; --release --switch goes back)
was=$(kind_of "$bin/crane")
run mkdir -p "$bin"
run ln -sfn "$venv/bin/crane" "$bin/crane"
[ "$was" = release ] && say "crane is this checkout now; the release stays in $relbin (install.sh --release --switch: back to it)"
[ "$dry" = 1 ] || "$bin/crane" --version
case ":$PATH:" in *":$bin:"*) ;; *) say "add $bin to PATH (e.g. in ~/.bashrc: export PATH=\"$bin:\$PATH\")" ;; esac

gpu_driver "$venv/bin/python"

# 5. the T2 player from the release (crane/update.py: sha256 checked, current + prev in the player store)
if [ "$player" = 1 ]; then
  run "$venv/bin/python" -I -m crane update --player-only
fi

# 6. the install record (crane update and crane doctor key off it)
run "$venv/bin/python" -I -m crane.install record --kind dev --components "core${extras:+,$(IFS=,; echo "${extras[*]}")}$([ "$player" = 1 ] && echo ,player)"

# 7. a terminal run without components: the wizard takes over
if [ "$wizard" = 1 ]; then
  say "handing over to crane setup"
  exec "$venv/bin/python" -I -m crane setup </dev/tty
fi
say "done. Next: crane doctor"
}

main "$@"
