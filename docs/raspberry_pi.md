# JobApply on a Raspberry Pi

The app runs in a rootless Podman container that belongs to its own Linux user.
Files: `deploy/Containerfile`, `deploy/jobapply.service` (the systemd unit),
`deploy/firewall.nft`, `deploy/setup_pi.sh`, and two checks,
`deploy/test_firewall.sh` and `deploy/check_network.sh`.

What keeps it contained:

- The `jobapply` user has no `sudo` and is in no other group, Docker's included.
- Inside, the program is not root, has no privileges to gain, and can write only
  to `/data`, `/claude` and a temporary folder.
- `firewall.nft` stops that user from opening connections to the Pi itself, the
  home network and Tailscale, apart from looking up names.
- The port is open to the Pi alone. Visitors come through the Cloudflare tunnel
  and must pass Access ([ADR-018](adr/018-one-address-behind-cloudflare-access.md)).

It is written for Debian 12 and its Podman 4.3, so nothing else on the Pi has to
be upgraded. The service does not start when the firewall did not load.

## Order of work

1. Turn on the kernel's memory limits, which Raspberry Pi OS leaves off. When
   `memory` is not in `/sys/fs/cgroup/cgroup.controllers`, add
   `cgroup_enable=memory cgroup_memory=1` to the end of the one line in
   `/boot/firmware/cmdline.txt` (keep it one line) and restart the Pi. First
   check that its other containers start by themselves:
   `docker ps -aq | xargs docker inspect -f '{{.Name}} {{.HostConfig.RestartPolicy.Name}}'`
2. `sudo bash deploy/setup_pi.sh` from a checkout. It installs Podman, makes the
   user, loads the firewall, builds the image and starts the app with an invented
   person. Running it again after `git pull` updates the app; a draft being
   written at that moment is lost.
3. `sudo bash deploy/check_network.sh` with the addresses of the router, the
   Pi's other services and another Tailscale machine. All must be blocked.
4. Create the Cloudflare Access application, then the tunnel route.
5. Stop the app on the PC and copy the data with the paths it will have inside:
   `python scripts/copy_data.py <folder> --source ~/jobapply-data --stored-as /data --copy`
6. Keep the PC's copy until the Pi has run well and a backup has been restored.

The app's log: `sudo journalctl _UID=$(id -u jobapply) -f`.

`~jobapply/jobapply.env` holds the public address, the Access settings and
`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`. It is readable by that user
only and is never committed.

The resume's line breaks depend on Carlito, the stand-in for Calibri, and on the
LibreOffice version. Compare one resume's PDF after changing the image.
