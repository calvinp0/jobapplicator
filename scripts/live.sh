#!/usr/bin/env bash
# The app for everyday use, from its own copy of the finished code.
#
# `make dev` restarts the server whenever a file in this checkout changes, which
# stops a draft that is being written. This runs a separate copy, kept at the
# last commit of `main`, that changes only when this script is started again.
#
#   JOBAPPLY_LIVE_DIR  where the copy is kept (default: ~/jobapply-live)
#   JOBAPPLY_LIVE_REF  what it runs (default: main)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIVE="${JOBAPPLY_LIVE_DIR:-$HOME/jobapply-live}"
REF="${JOBAPPLY_LIVE_REF:-main}"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-5173}"
API_BASE="http://127.0.0.1:${API_PORT}"

# See dev.sh: pinned so that a change of the CLI's default changes nothing here.
export JOBAPPLY_CLAUDE_MODEL="${JOBAPPLY_CLAUDE_MODEL-claude-opus-5-5}"

for port in "$API_PORT" "$WEB_PORT"; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "Port $port is in use. Stop the app that is running (Ctrl+C in its terminal), then try again." >&2
    exit 1
  fi
done

commit="$(git -C "$ROOT" rev-parse --verify "$REF^{commit}")"
if [[ ! -e "$LIVE" ]]; then
  git -C "$ROOT" worktree add --quiet --detach "$LIVE" "$commit"
elif [[ ! -e "$LIVE/.git" ]]; then
  echo "$LIVE exists and is not a copy of this project. Set JOBAPPLY_LIVE_DIR to another folder." >&2
  exit 1
else
  # Refuses, and changes nothing, when files in the copy were edited.
  git -C "$LIVE" checkout --quiet --detach "$commit"
fi

cd "$LIVE/frontend"
lock="$(sha256sum package-lock.json | cut -d' ' -f1)"
if [[ "$(cat node_modules/.live-lock 2>/dev/null)" != "$lock" ]]; then
  npm ci --no-audit --no-fund
  echo "$lock" > node_modules/.live-lock
fi
built="$commit $API_BASE"
if [[ "$(cat node_modules/.live-built 2>/dev/null)" != "$built" ]]; then
  VITE_API_BASE="$API_BASE" npm run build
  echo "$built" > node_modules/.live-built
fi

# shellcheck source=scripts/data_root.sh
source "$LIVE/scripts/data_root.sh"

pids=()
cleanup() {
  trap - EXIT INT TERM
  echo "Stopping..."
  kill "${pids[@]}" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd "$LIVE/backend" && exec uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT") &
pids+=($!)
(exec ./node_modules/.bin/vite preview --host 127.0.0.1 --port "$WEB_PORT" --strictPort) &
pids+=($!)

echo
echo "Running $(git -C "$LIVE" log -1 --format='%h %s')"
echo "Open http://127.0.0.1:${WEB_PORT}"
echo "To update: stop it when no draft is being written, and run make live again."
echo
wait -n
