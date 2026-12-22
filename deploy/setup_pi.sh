#!/usr/bin/env bash
# Sets JobApply up on a Debian 12 computer, or updates it. Run from a checkout:
#   sudo bash deploy/setup_pi.sh
#
# It adds packages, one Linux user, one firewall table and that user's service.
# It changes nothing of Docker's, opens no port to the network, and does not
# touch the data folder once something is in it.
set -euo pipefail

APP_USER=jobapply
repo="$(cd "$(dirname "$0")/.." && pwd)"
say() { printf '\n== %s\n' "$*"; }
stop() { echo "Stopped: $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || stop "run it with sudo."
grep -qw memory /sys/fs/cgroup/cgroup.controllers ||
  stop "the kernel's memory limits are off. See docs/raspberry_pi.md, step 1."
dns="$(awk '/^nameserver [0-9.]+$/ { print $2; exit }' /etc/resolv.conf)"
[[ -n $dns ]] || stop "no IPv4 nameserver in /etc/resolv.conf."

say "Packages"
packages=(podman slirp4netns uidmap fuse-overlayfs crun nftables dbus-user-session git)
dpkg -s "${packages[@]}" >/dev/null 2>&1 ||
  { apt-get update -q && apt-get install -y -q --no-install-recommends "${packages[@]}"; }

say "User $APP_USER"
id "$APP_USER" >/dev/null 2>&1 || useradd --create-home --shell /usr/sbin/nologin "$APP_USER"
uid="$(id -u "$APP_USER")"
home="$(getent passwd "$APP_USER" | cut -d: -f6)"
[[ "$(id -Gn "$APP_USER")" == "$APP_USER" ]] || stop "$APP_USER is in other groups: $(id -Gn "$APP_USER")."
grep -q "^$APP_USER:" /etc/subuid || stop "$APP_USER has no range in /etc/subuid."
chmod 700 "$home"

say "Firewall for that user (names from $dns)"
install -D -m 644 "$repo/deploy/firewall.nft" /etc/jobapply/firewall.nft
cat > /etc/systemd/system/jobapply-firewall.service <<UNIT
[Unit]
Description=Keep $APP_USER off the home network
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target user@$uid.service
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -D jobapply_uid=$uid -D jobapply_dns=$dns -f /etc/jobapply/firewall.nft

[Install]
WantedBy=multi-user.target
UNIT
# Without the firewall, nothing of this user's starts.
install -d "/etc/systemd/system/user@$uid.service.d"
printf '[Unit]\nRequires=jobapply-firewall.service\nAfter=jobapply-firewall.service\n' \
  > "/etc/systemd/system/user@$uid.service.d/firewall.conf"
systemctl daemon-reload
systemctl enable --quiet jobapply-firewall.service
# Loading the table again replaces it in one step, so a running app stays covered.
systemctl start jobapply-firewall.service
/usr/sbin/nft -D "jobapply_uid=$uid" -D "jobapply_dns=$dns" -f /etc/jobapply/firewall.nft
/usr/sbin/nft list table inet jobapply >/dev/null || stop "the firewall did not load."

loginctl enable-linger "$APP_USER"
for _ in $(seq 20); do [[ -S /run/user/$uid/bus ]] && break; sleep 1; done
as_app() {
  (cd "$home" && setpriv --reuid "$uid" --regid "$(id -g "$APP_USER")" --init-groups env -i \
    HOME="$home" USER="$APP_USER" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="/run/user/$uid" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@")
}

say "Code and image"
if [[ -n ${JOBAPPLY_IMAGE_TAR:-} ]]; then
  as_app podman load -q < "$JOBAPPLY_IMAGE_TAR"
else
  # /tmp is emptied at the next start.
  build="$(as_app mktemp -d /tmp/jobapply-build.XXXXXX)"
  git -c safe.directory="$repo" -C "$repo" archive HEAD | as_app tar -x -C "$build"
  as_app podman build -t localhost/jobapply:latest -f "$build/deploy/Containerfile" "$build"
fi

say "Folders and service"
as_app mkdir -p -m 700 "$home/data" "$home/claude"
as_app mkdir -p "$home/.config/systemd/user"
if [[ -z "$(ls -A "$home/data")" ]]; then
  tar -c -C "$repo/examples" candidate_context | as_app tar -x -C "$home/data"
  echo "Started with the invented person."
fi
[[ -e $home/jobapply.env ]] || as_app sh -c "umask 077 && : > '$home/jobapply.env'"
as_app sh -c "cat > '$home/.config/systemd/user/jobapply.service'" < "$repo/deploy/jobapply.service"
as_app systemctl --user daemon-reload
as_app systemctl --user enable --quiet jobapply.service
as_app systemctl --user restart jobapply.service

answers() { (exec 3<>/dev/tcp/127.0.0.1/8020) 2>/dev/null; }
for _ in $(seq 60); do answers && break; sleep 1; done
sleep 10  # long enough to notice an app that starts and stops again
as_app systemctl --user is-active jobapply.service && answers || stop "the app did not stay up."
say "Running on 127.0.0.1:8020, for this computer only"
