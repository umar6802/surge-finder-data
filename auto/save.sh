#!/usr/bin/env bash
# Runs the updaters and saves the result to main.
# If somebody else saved in the meantime (the daily check, or another run), it starts
# again from their version, so nothing is ever overwritten. It never force-pushes.
set -euo pipefail
GROUP="${1:-live}"
TMP="$(mktemp -d)"   # scratch files live outside the repository, so they can never be committed
if [ "${LOOK_ONLY:-false}" = "true" ]; then
  echo "Look only: showing what would change, saving nothing."
  python3 -m auto.run --group "$GROUP" --dry-run
  exit 0
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for attempt in 1 2 3 4 5; do
  git fetch --quiet --depth 1 origin main
  git reset --quiet --hard FETCH_HEAD
  rm -f "$TMP/msg"
  python3 -m auto.run --group "$GROUP" --cache-dir "$TMP/raw" --message-file "$TMP/msg"
  if [ -z "$(git status --porcelain -- data.json auto/state.json)" ]; then
    echo "Nothing to save."
    exit 0
  fi
  python3 -c "import json;json.load(open('data.json'));json.load(open('auto/state.json'))"
  git add data.json auto/state.json
  git commit --quiet -m "$(cat "$TMP/msg" 2>/dev/null || echo 'Auto update')"
  if git push --quiet origin HEAD:main; then
    echo "Saved."
    exit 0
  fi
  echo "The save was not accepted (most likely someone else saved first). Starting again from the newest version."
  sleep $((attempt * 4))
done
echo "Could not save after 5 tries."
exit 1
