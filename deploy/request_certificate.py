"""Request/renew the private viewer certificate using interactive DNS-01.

Run as the normal user, not root. Certbot displays a TXT record to add to DNS.
This initial manual workflow does NOT provide automatic renewal: repeat it
before expiry, or configure a DNS API authentication hook for automation.
Private keys and ACME account state stay in the ignored .deploy/acme folder.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOMAIN = "rlviz.himanshusingh.ai"


def main():
    if os.geteuid() == 0:
        raise SystemExit("Run certificate issuance as your normal user, without sudo")
    os.umask(0o077)
    state = REPO / ".deploy/acme"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    command = [
        "uv",
        "run",
        "--no-project",
        "--with",
        "certbot==5.8.0",
        "certbot",
        "certonly",
        "--manual",
        "--preferred-challenges",
        "dns",
        "--agree-tos",
        "--register-unsafely-without-email",
        "--config-dir",
        str(state / "config"),
        "--work-dir",
        str(state / "work"),
        "--logs-dir",
        str(state / "logs"),
        "--cert-name",
        DOMAIN,
        "-d",
        DOMAIN,
    ]
    subprocess.run(command, check=True)
    print("Certificate obtained. Install it with: sudo python3 -B deploy/install.py")
    print(
        "Manual DNS issuance is not auto-renewing; repeat this workflow before expiry."
    )


if __name__ == "__main__":
    main()
