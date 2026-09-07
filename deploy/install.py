"""Install the prepared gateway as a restricted system service (requires sudo).

Does not change DNS, firewall rules, GitHub, or the existing viewer process.
Existing releases are retained for recovery. The public homepage stays on GitHub.
"""

from __future__ import annotations

import getpass
import hashlib
import io
import os
import shutil
import socket
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from prepare import CADDY_SHA256, CADDY_VERSION, REPO

CONFIG = Path("/etc/rlviz-web")
SERVICE = Path("/etc/systemd/system/rlviz-web.service")
INSTALL_BINARY = Path("/usr/local/lib/rlviz-web/caddy")
DOMAIN = "rlviz.himanshusingh.ai"
SITE = Path("/srv/rlviz.himanshusingh.ai")


def validate_certificate(certificate_dir: Path):
    fullchain = certificate_dir / "fullchain.pem"
    key = certificate_dir / "privkey.pem"
    if not fullchain.is_file() or not key.is_file():
        raise SystemExit(
            "First run: python3 deploy/request_certificate.py (DNS verification)"
        )
    subprocess.run(
        [
            "openssl",
            "verify",
            "-purpose",
            "sslserver",
            "-verify_hostname",
            DOMAIN,
            "-CApath",
            "/etc/ssl/certs",
            "-untrusted",
            str(fullchain),
            str(fullchain),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(
        [
            "openssl",
            "x509",
            "-in",
            str(fullchain),
            "-noout",
            "-checkend",
            "604800",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    certificate_public_key = subprocess.check_output(
        [
            "openssl",
            "x509",
            "-in",
            str(fullchain),
            "-pubkey",
            "-noout",
        ]
    )
    private_public_key = subprocess.check_output(
        [
            "openssl",
            "pkey",
            "-in",
            str(key),
            "-pubout",
            "-passin",
            "pass:",
        ]
    )
    if certificate_public_key != private_public_key:
        raise SystemExit("Certificate and private key do not match")
    return fullchain.read_bytes(), key.read_bytes()


def atomic_write(path: Path, content: bytes, mode: int):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
    temporary.replace(path)


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run: sudo python3 deploy/install.py")
    prepared = (REPO / ".deploy/prepared").resolve(strict=True)
    if not prepared.is_relative_to(REPO / ".deploy"):
        raise SystemExit("Prepared release is outside the build directory")
    public = prepared / "site"
    if (
        not (public / "rlviz/index.html").is_file()
        or not (public / "rlviz/app.js").is_file()
    ):
        raise SystemExit("Run python3 deploy/prepare.py first")
    for path in public.rglob("*"):
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise SystemExit(f"Refusing nonregular exported asset: {path}")
        if any(part.startswith(".") for part in path.relative_to(public).parts):
            raise SystemExit(f"Refusing hidden exported asset: {path}")
    fullchain_bytes, key_bytes = validate_certificate(
        REPO / ".deploy/acme/config/live" / DOMAIN
    )
    subprocess.run(
        [
            "curl",
            "-fsS",
            "--max-time",
            "10",
            "-o",
            "/dev/null",
            "http://127.0.0.1:8095/",
        ],
        check=True,
    )
    running = subprocess.run(
        ["systemctl", "is-active", "--quiet", "rlviz-web"], check=False
    )
    if running.returncode != 0:
        for port in (80, 443):
            with socket.socket() as probe:
                try:
                    probe.bind(("0.0.0.0", port))
                except OSError as exc:
                    raise SystemExit(
                        f"Port {port} is occupied; existing services were not changed: {exc}"
                    )
    if (
        SERVICE.exists()
        and "ExecStart=/usr/local/lib/rlviz-web/caddy" not in SERVICE.read_text()
    ):
        raise SystemExit("Existing rlviz-web.service is not managed by this deployment")
    archive = REPO / f".deploy/tools/caddy_{CADDY_VERSION}_linux_amd64.tar.gz"
    payload = archive.read_bytes()
    if hashlib.sha256(payload).hexdigest() != CADDY_SHA256:
        raise SystemExit("Caddy archive checksum mismatch")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as bundle:
        member = bundle.getmember("caddy")
        if not member.isfile():
            raise SystemExit("Invalid Caddy archive member")
        stream = bundle.extractfile(member)
        assert stream is not None
        binary_bytes = stream.read()
    CONFIG.mkdir(mode=0o700, parents=True, exist_ok=True)
    INSTALL_BINARY.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    atomic_write(INSTALL_BINARY, binary_bytes, 0o755)
    auth = CONFIG / "auth.caddy"
    if not auth.exists():
        password = getpass.getpass(
            "Choose the RL viewer password (at least 16 characters): "
        )
        if (
            len(password) < 16
            or len(password.encode()) > 72
            or password != password.strip()
        ):
            raise SystemExit(
                "Use at least 16 characters, at most 72 UTF-8 bytes, without edge whitespace"
            )
        if getpass.getpass("Repeat password: ") != password:
            raise SystemExit("Passwords did not match")
        hashed = subprocess.run(
            [str(INSTALL_BINARY), "hash-password", "--algorithm", "bcrypt"],
            input=password + "\n",
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        del password
        if not hashed.startswith(("$2a$", "$2b$", "$2y$")) or "\n" in hashed:
            raise SystemExit("Unexpected password hash output")
        atomic_write(
            auth,
            (
                "(rlviz_auth) {\n\tbasic_auth {\n\t\trlviz " + hashed + "\n\t}\n}\n"
            ).encode(),
            0o600,
        )
    else:
        print("Keeping the existing password; credentials are not stored in Git.")
    tls_dir = CONFIG / "tls"
    tls_dir.mkdir(mode=0o700, exist_ok=True)
    atomic_write(tls_dir / "fullchain.pem", fullchain_bytes, 0o600)
    atomic_write(tls_dir / "privkey.pem", key_bytes, 0o600)
    atomic_write(CONFIG / "tls.caddy", (REPO / "deploy/tls.caddy").read_bytes(), 0o644)
    # Install into a fresh release, with no .git directory or source archives.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    release = SITE / "releases" / stamp
    release.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    shutil.copytree(public, release)
    release.chmod(0o755)
    for path in release.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    config_bytes = (REPO / "deploy/Caddyfile").read_bytes()
    candidate = CONFIG / "Caddyfile.candidate"
    atomic_write(candidate, config_bytes, 0o644)
    environment = {
        **os.environ,
        "RLVIZ_AUTH_FILE": str(auth),
        "RLVIZ_TLS_FILE": str(CONFIG / "tls.caddy"),
        "CREDENTIALS_DIRECTORY": str(tls_dir),
        "SITE_ROOT": str(release),
        "XDG_DATA_HOME": "/var/lib/rlviz-web/data",
        "XDG_CONFIG_HOME": "/var/lib/rlviz-web/config",
    }
    # Check syntax without starting a listener or certificate provisioning.
    # Avoid creating the service's certificate store as root during this check.
    subprocess.run(
        [
            str(INSTALL_BINARY),
            "adapt",
            "--config",
            str(candidate),
            "--adapter",
            "caddyfile",
        ],
        env=environment,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    current_config = CONFIG / "Caddyfile"
    if current_config.exists():
        shutil.copyfile(current_config, CONFIG / f"Caddyfile.{stamp}.backup")
    candidate.replace(current_config)
    link = SITE / f"current-{stamp}"
    link.symlink_to(release, target_is_directory=True)
    link.replace(SITE / "current")
    # The config is public, while only PID 1 can read the root-only credential.
    CONFIG.chmod(0o755)
    atomic_write(SERVICE, (REPO / "deploy/rlviz-web.service").read_bytes(), 0o644)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "rlviz-web"], check=True)
    subprocess.run(["systemctl", "restart", "rlviz-web"], check=True)
    subprocess.run(["systemctl", "is-active", "--quiet", "rlviz-web"], check=True)
    print("Private gateway process is running; username: rlviz")
    print(
        "Verify HTTPS and login from Berkeley VPN. Public homepage hosting is unchanged."
    )
    print("The existing viewer at 127.0.0.1:8095 was left running unchanged.")
    print("Logs: sudo journalctl -u rlviz-web -n 50 --no-pager")


if __name__ == "__main__":
    main()
