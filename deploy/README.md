# Public homepage, private RL viewer

The homepage stays on GitHub Pages at `https://himanshusingh.ai`. This repository
can remain private while its Pages site is public using the owner's GitHub
Pro/education entitlement. Pages publishes branch `rlviz`, root directory.
The `main` branch and existing homepage contents are unchanged.

The public `/rlviz/` page only redirects to
`https://rlviz.himanshusingh.ai/rlviz/`, preserving the query and fragment.
It contains no viewer assets, experiment data, or credentials. `_config.yml`
excludes the deployment directory from Pages publication.

The separate hostname is served by this always-on machine, hbox. Its campus
network currently prevents public inbound connections; connect through Berkeley
VPN to reach it. HTTPS password authentication is also enforced on every route,
so privacy does not rely solely on that network restriction. Reachability from
an actual VPN client must be verified separately from local service health.

The existing viewer at `127.0.0.1:8095` supplies live APIs and videos. Only its
three frontend assets are copied and adapted to the `/rlviz` prefix. The RL
worktree, process, data, and model weights are not moved or published to GitHub.

## DNS

Keep the homepage pointed at GitHub Pages. Do not point the apex at hbox.

| Type | Name | Value |
| --- | --- | --- |
| A | @ | 185.199.108.153 |
| A | @ | 185.199.109.153 |
| A | @ | 185.199.110.153 |
| A | @ | 185.199.111.153 |
| CNAME | www | hgaurav2k.github.io |
| A | rlviz | 136.152.142.115 |

Confirm the machine's address is still assigned before changing it. Preserve
email records and unrelated DNS. Do not add an IPv6 record without verifying
inbound IPv6 routing and its access restrictions. GitHub manages the homepage
certificate independently of the viewer certificate below.

## Prepare and test (no root)

```bash
python3 deploy/prepare.py
python3 -m unittest discover -s deploy -p 'test_*.py' -v
node --check .deploy/prepared/site/rlviz/app.js
```

Preparation verifies the pinned official Caddy 2.11.4 Linux x86-64 archive and
exports only `rlviz/index.html`, `rlviz/app.js`, and `rlviz/style.css` to a fresh
ignored `.deploy/release-*/site` directory. Metadata is outside the document
root. Re-run preparation and installation when the viewer frontend changes.

The tests use disposable loopback gateways and a mock backend. They check
authentication, API forwarding, credential stripping, security headers,
same-origin enforcement, and video byte ranges without changing the real viewer.

Optional browser check against the real viewer (installed Google Chrome):

```bash
uv run --no-project --with playwright python deploy/smoke_browser.py
```

This creates its own temporary loopback gateway with a random test password.
Opening an episode may request ordinary cached/on-demand CPU scoring. The
screenshot stays in `.deploy/browser-smoke.png`, not Git or the public site.

## Obtain the viewer's HTTPS certificate

Public HTTP/TLS certificate challenges cannot reach hbox through the campus
network. Use DNS-01 instead, as the normal user:

```bash
python3 deploy/request_certificate.py
```

Certbot prints a TXT record for `_acme-challenge.rlviz.himanshusingh.ai`.
At GoDaddy, enter `_acme-challenge.rlviz` in the record's name field. Add the
displayed value, then confirm it resolves through the authoritative nameservers
and public resolvers before pressing Enter. Values change between challenges;
do not reuse an old value from a transcript.

Private keys and ACME account state stay under `.deploy/acme` with restrictive
permissions and are ignored by Git. Never share or commit this directory.
The helper pins Certbot 5.8.0 and uses an ACME account without an email address.

**Manual DNS issuance does not auto-renew.** Repeat this command before expiry,
publish the newly requested TXT value, and re-run the installer to load the new
certificate. `certbot renew` alone is not sufficient without a DNS API hook.
For unattended operation, configure a narrowly scoped DNS API integration;
that requires separate DNS-provider access and is not configured here.

## Install on hbox

After issuance and preparation:

```bash
sudo python3 -B deploy/install.py
```

The installer verifies the certificate's trusted chain, hostname, remaining
lifetime, and matching key before making system changes. On first installation
it prompts locally for a strong viewer password; the username is `rlviz`.
Reinstallation retains the existing password. Only its bcrypt hash is stored,
in root-only `/etc/rlviz-web/auth.caddy`; no credentials enter Git.

Deployment-specific system paths:

- `/usr/local/lib/rlviz-web/caddy`: verified server binary.
- `/etc/rlviz-web/`: configuration, root-only authentication and TLS files.
- `/etc/systemd/system/rlviz-web.service`: restricted dynamic-user gateway.
- `/srv/rlviz.himanshusingh.ai/releases/` and `current`: viewer asset releases.
- `/var/lib/rlviz-web/`: systemd-managed gateway state.

Systemd credentials deliver the authentication hash and TLS files to the
service. The installer restarts only this managed gateway. It does not change
DNS, firewall rules, GitHub settings, or the existing viewer process, and does
not grant a general sudo exemption. Old releases and Caddy configs are retained.
Any earlier apex-hosting release under `/srv/himanshusingh.ai/` is not deleted,
but the new configuration does not serve it.

The gateway restarts at boot. The backend is externally managed and must also
be started on loopback port 8095 after a reboot. If it is unavailable, viewer
API requests return 502; the public homepage on GitHub is unaffected. Do not
expose port 8095 to the network as a workaround.

## Verify

From Berkeley VPN, without disabling certificate validation:

```bash
curl -I https://himanshusingh.ai/
curl -I https://rlviz.himanshusingh.ai/rlviz/
curl -I https://rlviz.himanshusingh.ai/rlviz/api/runs
curl -I https://rlviz.himanshusingh.ai/rlviz/media
curl --user rlviz https://rlviz.himanshusingh.ai/rlviz/api/runs
```

Expect a public homepage, 401 for every unauthenticated viewer route, and
authenticated JSON for the final command (curl prompts for the viewer password).
Open `https://himanshusingh.ai/rlviz/` in a browser to test the redirect, login,
episode loading, video seeking, and critic plots. Verify the homepage and
existing `/trackr/` and `/hop/` project pages without VPN as well; those remain
on GitHub Pages, not this gateway.

The authentication boundary includes the private hostname's root, static files,
APIs, errors, and videos. The proxy strips credentials before forwarding,
disables caching, and preserves Host for the backend's Origin/Host check.
Unprefixed `/api` and `/media` routes are not forwarded. A private source
repository is not access control for its published Pages site.

```bash
sudo journalctl -u rlviz-web -n 50 --no-pager
```

Do not treat an active systemd service or a successful local request as proof
that VPN clients can connect. Do not claim the viewer is live until its DNS,
trusted HTTPS, authentication, and client connectivity have been checked.

## Recovery

To stop only the new gateway: `sudo systemctl disable --now rlviz-web`.
The local viewer and GitHub homepage are unaffected. Record the `current`
symlink before upgrades; old assets and configuration backups remain available.
Certificate keys and the existing password must remain private during recovery.

References: [GitHub Pages plans and DNS](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site),
[Let's Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge),
[Certbot manual renewal](https://eff-certbot.readthedocs.io/en/stable/using.html#manual),
[Caddy authentication](https://caddyserver.com/docs/caddyfile/directives/basic_auth).
