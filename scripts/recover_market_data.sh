#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
scratch="$(mktemp -d)"
target="$scratch/snapshot"

cleanup() {
  if [[ -d "$target" ]]; then
    git worktree remove --force "$target"
  fi
  rmdir "$scratch"
}
trap cleanup EXIT

git fetch --depth=1 --no-tags origin refs/heads/market-news-data
git worktree add --detach "$target" FETCH_HEAD
python3 scripts/fetch_dashboard.py --output "$target/data/market_dashboard.json"

# A non-fast-forward rejection leaves the newer publisher's snapshot intact.
GIT_TERMINAL_PROMPT=0 \
  GIT_CONFIG_COUNT=2 \
  GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0= \
  GIT_CONFIG_KEY_1=credential.helper GIT_CONFIG_VALUE_1='!gh auth git-credential' \
  bash scripts/publish_snapshot.sh "$target" market_dashboard.json
