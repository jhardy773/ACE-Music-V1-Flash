#!/usr/bin/env bash
# Safely fetch upstream ACE-Music/ACE-Music-V1-Flash and preview or rebase producer/main.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

if ! git remote get-url upstream >/dev/null 2>&1; then
  git remote add upstream https://github.com/ACE-Music/ACE-Music-V1-Flash.git
fi

git fetch upstream main

BRANCH="$(git branch --show-current)"
AHEAD="$(git rev-list --count upstream/main..HEAD)"
BEHIND="$(git rev-list --count HEAD..upstream/main)"

echo "Branch: $BRANCH ($AHEAD ahead, $BEHIND behind upstream/main)"

if [ "$BEHIND" -eq 0 ]; then
  echo "Already up to date with upstream/main."
  exit 0
fi

if [ "${1:-}" = "--rebase" ]; then
  if [ -n "$(git status --porcelain)" ]; then
    echo "Working tree has uncommitted changes; commit or stash before rebasing." >&2
    exit 1
  fi
  git rebase upstream/main
  echo "Rebased $BRANCH onto upstream/main. Run cargo test --locked && python -m unittest discover -s src/tests -t src."
else
  echo "New upstream commits:"
  git log --oneline HEAD..upstream/main
  echo ""
  echo "Run '$0 --rebase' to rebase $BRANCH onto upstream/main."
fi
