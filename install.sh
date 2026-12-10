#!/usr/bin/env bash
# Install crane: the repo, uv, a Python 3.12 venv at <repo>/.venv with crane and its extras, and ~/.local/bin/crane.
#
#   ./install.sh                     # on a terminal: core and the wizard's extra, then `crane setup` asks the rest
#   ./install.sh [--yes] [--dir D] [--components core,fast,gpu,view,field,data,setup,player] [--domains boat,...]
#                [--no-clone] [--dry-run]
#   ./install.sh --release [--version V] [--adopt | --bin DIR] [--no-desktop] [--yes] [--dry-run]
#   curl -fsSL https://github.com/1unarzDev/crane_sim/releases/download/vX.Y.Z/install.sh | bash -s -- --release --version X.Y.Z --yes
#
# --release installs what a member needs and nothing else: the release wheel (sha256 checked) as a uv tool, the
# release player (crane update --player-only), a desktop entry that opens the sim window, and the install record
# (~/.local/share/crane/install.json). No clone, no Unity, no dev extras. A crane already on PATH without a record
# is left as it is: --adopt records it in place, --bin DIR puts the release crane beside it in DIR.
#
# From a checkout it installs that checkout; otherwise it clones (or updates) the repo into --dir (default
# ~/crane_ml). Idempotent, never uses sudo, prints every step before it runs it. --dry-run prints them only.
# Components: core (numpy, pyyaml; always), fast (numba), gpu (jax CUDA 12), view (PySide6, pyqtgraph),
# field (mcap), data (pyarrow, for parquet), setup (rich, questionary), player (the release T2 player, sha256
# checked, into ~/.local/share/crane/player through `crane update --player-only`; without a release yet it says
# how to get one). A terminal run without --yes or --components installs core and setup, then hands over to
# `crane setup` (the wizard: components, domains, sizes, the player, crane doctor).
set -euo pipefail
# All of it in one function run on the last line, so a download cut short runs nothing.
main() {

yes=0 dir='' components=core domains='' clone=1 dry=0 given=0 player=0
release=0 version='' adopt=0 bindir='' desktop=1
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
    --version) version=${2#v}; shift 2 ;;
    --adopt) adopt=1; shift ;;
    --bin) bindir=$2; shift 2 ;;
    --no-desktop) desktop=0; shift ;;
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

# The kind of a crane found on PATH: dev (a checkout's venv), cluster (/opt/crane_ml, its updater owns it), else other.
kind_of() {
  local real; real=$(readlink -f "$1" 2>/dev/null || echo "$1")
  case $real in
    /opt/crane_ml/*|/opt/crane-venv/*) echo cluster ;;
    */.venv/bin/crane) [ -f "${real%/.venv/bin/crane}/pyproject.toml" ] && echo dev || echo other ;;
    *) echo other ;;
  esac
}

if [ "$release" = 1 ]; then
  [ "$dry" = 1 ] || command -v curl >/dev/null || die "curl is needed to fetch the release"
  [ "$dry" = 1 ] || command -v zstd >/dev/null || die "zstd is needed to unpack the player (e.g. sudo apt install zstd)"
  record=$HOME/.local/share/crane/install.json
  existing=$(command -v crane || true)
  if [ -n "$existing" ] && [ ! -f "$record" ]; then
    kind=$(kind_of "$existing")
    if [ "$adopt" = 1 ]; then
      [ "$kind" = other ] && die "crane at $existing is not a checkout or a cluster install: --bin DIR installs beside it"
      run "$existing" --version
      py=$(dirname "$(readlink -f "$existing")")/python
      run "$py" -m crane.install record --kind "$kind" --components core
      say "adopted $existing ($kind) as it is"; exit 0
    elif [ -z "$bindir" ]; then
      say "found crane at $existing ($kind) and no install record; it stays as it is"
      [ "$kind" = cluster ] && say "a cluster-managed install: its own updater keeps it current"
      die "re-run with --adopt (record it in place) or --bin DIR (the release crane beside it in DIR)"
    fi
  fi
  [ -n "$RELEASES" ] || need_repo "install a release from"
  find_uv
  bindir=${bindir:-$HOME/.local/bin}
  base=${RELEASES%/}
  case $base in *://*) ;; *) base="file://$(cd "$base" && pwd)" ;; esac
  if [ -n "$version" ]; then url="$base/download/v$version"; else url="$base/latest/download"; fi
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  say "plan: the release wheel from $url, uv tool crane in $bindir, the player, the install record"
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
  run env UV_TOOL_BIN_DIR="$bindir" "$uv" tool install --quiet --force --python 3.12 "$tmp/$wheel"
  crane="$bindir/crane"
  "$crane" --version
  py=$(dirname "$(readlink -f "$crane")")/python
  run "$crane" update --player-only ${version:+--version "$version"}
  run "$py" -m crane.install record --kind release --components core,player
  if [ "$desktop" = 1 ] && [ "$(uname -s)" = Linux ]; then run "$py" -m crane.install desktop; fi
  case ":$PATH:" in *":$bindir:"*) ;; *) say "add $bindir to PATH (e.g. in ~/.bashrc: export PATH=\"$bindir:\$PATH\")" ;; esac
  say "done. Next: crane doctor, then crane sim up"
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
  repo=${dir:-$HOME/crane_ml}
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

# 4. the command
run mkdir -p "$bin"
run ln -sfn "$venv/bin/crane" "$bin/crane"
[ "$dry" = 1 ] || "$bin/crane" --version
case ":$PATH:" in *":$bin:"*) ;; *) say "add $bin to PATH (e.g. in ~/.bashrc: export PATH=\"$bin:\$PATH\")" ;; esac

# 5. the T2 player from the release (crane/update.py: sha256 checked, current + prev in the player store)
if [ "$player" = 1 ]; then
  run "$venv/bin/python" -m crane update --player-only
fi

# 6. the install record (crane update and crane doctor key off it)
run "$venv/bin/python" -m crane.install record --kind dev --components "core${extras:+,$(IFS=,; echo "${extras[*]}")}$([ "$player" = 1 ] && echo ,player)"

# 7. a terminal run without components: the wizard takes over
if [ "$wizard" = 1 ]; then
  say "handing over to crane setup"
  exec "$venv/bin/python" -m crane setup </dev/tty
fi
say "done. Next: crane doctor"
}

main "$@"
