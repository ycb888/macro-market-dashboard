#!/usr/bin/env bash
set -euo pipefail

worktree="$1"
file="$2"

if git -C "$worktree" rev-parse --verify --quiet HEAD >/dev/null; then
  git -C "$worktree" add -- "data/$file"
else
  git -C "$worktree" add -- data/market_news.json data/market_dashboard.json
fi
if git -C "$worktree" diff --cached --quiet; then
  exit 0
fi
git -C "$worktree" -c user.name='github-actions[bot]' \
  -c user.email='41898282+github-actions[bot]@users.noreply.github.com' commit -m "Refresh $file"
git -C "$worktree" push origin HEAD:refs/heads/market-news-data
