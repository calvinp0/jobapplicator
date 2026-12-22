#!/usr/bin/env bash
# From inside the running container: what can it reach? Run this before real
# data goes in. Every address given must be blocked, and the internet open.
#   sudo bash deploy/check_network.sh 192.168.1.1:80 127.0.0.1:8010 <tailscale address>:22
set -euo pipefail
uid="$(id -u jobapply)"
cd /
exec setpriv --reuid "$uid" --regid "$(id -g jobapply)" --init-groups env -i HOME="$(getent passwd jobapply | cut -d: -f6)" \
  PATH=/usr/bin:/bin XDG_RUNTIME_DIR="/run/user/$uid" podman exec -i jobapply python - "$@" <<'PY'
import socket, sys
bad = 0
for target, wanted in [("api.anthropic.com:443", "open")] + [(t, "blocked") for t in sys.argv[1:]]:
    host, port = target.rsplit(":", 1)
    try:
        socket.create_connection((host, int(port)), 5).close()
        got = "open"
    except OSError:
        got = "blocked"
    bad |= got != wanted
    print(f"{'ok' if got == wanted else 'WRONG':6}{target:28}{got}")
sys.exit(bad)
PY
