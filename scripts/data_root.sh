# Sourced by dev.sh and the Makefile: picks the private data folder, and fills
# it the first time.
#
#   JOBAPPLY_DATA_ROOT  the folder to use (default: ~/jobapply-data)
#
# The first time, data an older version kept inside the checkout is copied
# there and checked (the original stays); otherwise the example person is.
_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export JOBAPPLY_DATA_ROOT="${JOBAPPLY_DATA_ROOT:-$HOME/jobapply-data}"

if [[ ! -e "$JOBAPPLY_DATA_ROOT/jobapply.db" && ! -d "$JOBAPPLY_DATA_ROOT/candidate_context" ]]; then
  if [[ -z "${JOBAPPLY_FRESH_DATA:-}" && -f "$_root/backend/jobapply.db" ]]; then
    echo "Copying your data out of the checkout to $JOBAPPLY_DATA_ROOT"
    python "$_root/scripts/copy_data.py" "$JOBAPPLY_DATA_ROOT" --copy || exit 1
  else
    echo "Starting a new data folder at $JOBAPPLY_DATA_ROOT with an example person"
    mkdir -p -m 700 "$JOBAPPLY_DATA_ROOT"
    cp -r "$_root/examples/candidate_context" "$JOBAPPLY_DATA_ROOT/candidate_context"
  fi
fi
echo "Data folder: $JOBAPPLY_DATA_ROOT"
unset _root
