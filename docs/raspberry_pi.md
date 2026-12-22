# JobApply on a Raspberry Pi

The app runs in a rootless Podman container that belongs to its own Linux user.
Files: `deploy/Containerfile`, `deploy/jobapply.container` (the systemd unit),
`deploy/firewall.nft`, and two checks, `deploy/test_firewall.sh` and
`deploy/check_network.sh`.

What keeps it contained:

- The `jobapply` user has no `sudo` and is in no other group, Docker's included.
- Inside, the program is not root, has no privileges to gain, and can write only
  to `/data`, `/claude` and a temporary folder.
- `firewall.nft` stops that user from opening connections to the Pi itself, the
  home network and Tailscale, apart from looking up names.
- The port is open to the Pi alone. Visitors come through the Cloudflare tunnel
  and must pass Access ([ADR-018](adr/018-one-address-behind-cloudflare-access.md)).

It needs Podman 5 or newer (for `pasta` networking), and the kernel's memory
control for the 3 GB limit: `memory` must be listed in
`/sys/fs/cgroup/cgroup.controllers`.

## Order of work

1. Build the image: `podman build -t localhost/jobapply -f deploy/Containerfile .`
   The build needs the network, which the firewall narrows afterwards.
2. Load the firewall, start the container with the example person, and run
   `deploy/check_network.sh` with the addresses of the router, the Pi's other
   services and another Tailscale machine. Every one must be blocked.
3. Create the Cloudflare Access application, then the tunnel route.
4. Stop the app on the PC and copy the data with the paths it will have inside:
   `python scripts/copy_data.py <folder> --source ~/jobapply-data --stored-as /data --copy`
5. Keep the PC's copy until the Pi has run well and a backup has been restored.

`~jobapply/jobapply.env` holds the public address, the Access settings and
`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`. It is readable by that user
only and is never committed.

The resume's line breaks depend on Carlito, the stand-in for Calibri, and on the
LibreOffice version. Compare one resume's PDF after changing the image.
