# Password-protected RL viewer on hbox

This branch adds an independent Caddy gateway. It does not modify the homepage,
the RL worktree, the running viewer, or the training data. The existing viewer
at `127.0.0.1:8095` supplies live APIs and videos; only its three static frontend
assets are copied and adapted to the `/rlviz` URL prefix during deployment.
Re-run preparation and installation after updating the viewer frontend.

## Prepare and test (no root)

From this repository:

```bash
python3 deploy/prepare.py
python3 -m unittest discover -s deploy -p 'test_*.py' -v
node --check .deploy/prepared/public/rlviz/app.js
```

Optional real-data browser check (uses installed Google Chrome):

```bash
uv run --no-project --with playwright python deploy/smoke_browser.py
```

This also creates only a temporary loopback gateway, but opening the real
episode can request ordinary cached/on-demand CPU scoring from the viewer.

Preparation downloads official Caddy 2.11.4 for Linux x86-64 and verifies the
pinned SHA-256 digest from the official GitHub release. It exports an allowlist
of tracked public assets into a fresh `.deploy/release-*/public` directory,
never the Git working directory itself. `.deploy` is ignored by Git. No model
weights, rollout files, credentials, Git metadata, or deployment scripts enter
the public document root. The viewer source remains outside this repository.

Tests start and terminate their own loopback-only gateway and mock backend.
They do not submit inference jobs to the real viewer or change its process.

## Install on this machine

```bash
sudo python3 -B deploy/install.py
```

This prompts locally for a strong password; the username is `rlviz`. Only its
bcrypt hash is stored, in root-only `/etc/rlviz-web/auth.caddy`. No password or
hash is committed to Git. A systemd credential supplies the hash to the
restricted dynamic service user. Reinstallation keeps the existing password.

The installer creates only these deployment-specific system paths:

- `/usr/local/lib/rlviz-web/caddy`: verified server binary.
- `/etc/rlviz-web/`: Caddy configuration and private authentication file.
- `/etc/systemd/system/rlviz-web.service`: dedicated gateway service.
- `/srv/himanshusingh.ai/releases/` and `current`: public site releases.
- `/var/lib/rlviz-web/`: systemd-managed certificate/configuration state.

It does not install a general sudo exemption, change the firewall, stop an
existing web server, stop the viewer, or change DNS/GitHub settings. It refuses
to take occupied ports. Old public releases and old Caddy configs are retained.
Review the installer before running it with sudo.

The gateway restarts after failures and at boot. The existing viewer remains
externally managed: after a reboot it must also be started on loopback port
8095. If it is down, the public homepage and login still work, but viewer API
requests fail closed with 502. Port 8095 must never be opened to the Internet.
No SSH tunnel is needed between gateway and backend because both are on hbox.

## DNS and first public verification

Do not change DNS until the gateway is installed and running. Preserve a copy
of the current records first. Leave MX, TXT, email, and unrelated subdomains
unchanged. This machine's currently observed public IPv4 is `136.152.142.115`;
confirm it is still assigned before changing DNS.

1. Replace the four GitHub Pages apex `A` records (`@`, `185.199.108.153` through
   `185.199.111.153`) with one `A` record: `@` -> `136.152.142.115`.
2. Change `www` from `hgaurav2k.github.io` to `himanshusingh.ai` as a CNAME.
3. Do not add an IPv6 record unless a stable address and inbound IPv6 routing
   have been verified. No apex AAAA record was present during inspection.
4. Ensure inbound TCP ports 80 and 443 are permitted by the host and campus
   network. A public IP and unused ports do not prove inbound reachability.
5. Caddy obtains and renews certificates automatically once DNS and connectivity
   work. Check `sudo journalctl -u rlviz-web -n 80 --no-pager` for issuance errors.

Verify from **outside this machine** without disabling certificate validation:

```bash
curl -I https://himanshusingh.ai/
curl -I https://himanshusingh.ai/rlviz/
curl -I https://himanshusingh.ai/rlviz/api/runs
curl -I https://himanshusingh.ai/rlviz/media
curl --user rlviz https://himanshusingh.ai/rlviz/api/runs
```

Expect 200 for the public homepage, 401 for all unauthenticated viewer routes,
and authenticated JSON for the final command (curl prompts for the password).
Also test real video seeking, critic plots, `/trackr/`, `/hop/`, and the `www`
redirect. The last two project pages are hosted in separate GitHub repositories;
their current routes are preserved through a verified-TLS GitHub origin proxy.

Do not report the site as deployed based only on `systemctl is-active`.

## GitHub privacy and project sites

Do not make the website repository private before public cutover is verified.
GitHub Free unpublishes Pages when its source repository becomes private.
Changing visibility may affect the inherited custom-domain routing for the
separate `/trackr/` and `/hop/` project sites; verify them again immediately
afterward. If that routing stops working, their owner must choose whether to
serve static copies here or change their Pages custom-domain configuration.
Those separate repositories are not modified by this installer.

The authentication boundary covers `/rlviz`, `/rlviz/`, static viewer assets,
all API routes, and videos, including byte-range requests. The gateway strips
credentials before forwarding to either origin, disables viewer caching, and
preserves Host so the backend's Origin/Host CSRF check continues to work.
Unknown root `/api` and `/media` routes are not forwarded. A private repository
alone is not access control for a published website.

## Recovery

To stop only this new gateway: `sudo systemctl disable --now rlviz-web`.
The old local viewer is unaffected. Previous public releases remain under
`/srv/himanshusingh.ai/releases/`; record the previous `current` symlink target
before upgrading. Restore the saved DNS records only if GitHub Pages is still
published. Avoid exposing the raw backend as a workaround for authentication
or certificate problems.

References: [Caddy HTTPS](https://caddyserver.com/docs/automatic-https),
[Caddy authentication](https://caddyserver.com/docs/caddyfile/directives/basic_auth),
[GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility).
