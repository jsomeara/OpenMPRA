# Linux user-service deployment

The installer targets `~/openmpra/OpenMPRA` on a Linux host with Python 3, user-level systemd, and access to the private database. It does not modify system Node or existing database/scraper services. Run it as the user who will own the service, not as root.

```bash
python3 ops/install-user.py --database-url http://127.0.0.1:22289/
```

It selects an available random five-digit loopback port, installs a checksum-verified Node 24 runtime, and downloads the latest public `jsomeara/OpenMPRA` main commit. Tests, typechecking, and a production build must pass. A temporary instance checks the catalog and representative pages before activation. Installation prints the chosen port, also stored in `~/openmpra/OpenMPRA/deploy.json`. Point your HTTPS reverse proxy or Cloudflare Tunnel at `http://127.0.0.1:PORT`.

User lingering must be enabled for boot startup without login. Check `loginctl show-user "$USER" -p Linger`. If it is disabled, an administrator must run `sudo loginctl enable-linger USERNAME`.

## Operation

- `openmpra-web.service` starts at boot and restarts five seconds after a crash.
- `openmpra-web-update.timer` checks main about every two minutes, with up to 15 seconds of jitter. GitHub or build failures leave the running app untouched. Failed commits have a 15-minute retry cooldown.
- An unhealthy activated release rolls back to the previous release. Builds and probes use isolated directories; the live catalog persists under `data/`.
- Source releases are under `releases/COMMIT`; `current` and `previous` are atomic symlinks. Releases are retained for rollback, so monitor disk space.
- GitHub archives are pinned to the discovered commit. No GitHub token or Git installation is needed for a public repository. Anyone authorized to push main can deploy code as the service user; protect that branch appropriately.
- The database index refreshes every 15 minutes independently of code updates. The app binds only to IPv4 loopback. Keep the upstream database private.

```bash
systemctl --user status openmpra-web.service
systemctl --user list-timers openmpra-web-update.timer
journalctl --user -u openmpra-web.service -n 100
journalctl --user -u openmpra-web-update.service -n 100
systemctl --user start openmpra-web-update.service
```

Change the port or source URL in `deploy.json`, then restart `openmpra-web.service`. Service-unit changes require reinstalling the unit files from `current/ops/` into `~/.config/systemd/user/` and running `systemctl --user daemon-reload`; code updates do not silently overwrite service configuration. Runtime upgrades likewise require an explicit administrator action. To freeze deployment, stop and disable `openmpra-web-update.timer`.

The unauthenticated GitHub API has rate limits; failed checks retry on the next timer invocation. No reboot is required to install. The installer refuses an existing deployment configuration to avoid overwriting it.
