"""Export only the private viewer's assets, adapted to its /rlviz prefix.

Does not change the RL worktree, launch inference, update DNS, or require root.
No public homepage files, repository metadata, or training data are exported.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

REPO = Path(__file__).resolve().parents[1]
DEFAULT_VIEWER = Path("/home/abc-dev/src/sia-abc-real-rl-runviz/training/runviz/static")
CADDY_VERSION = "2.11.4"
CADDY_SHA256 = "527fbf917c39189a1e3b31d34fa955601680b2d5c8055d2a87b8b9588dec7bb9"


def replace_once(text: str, before: str, after: str) -> str:
    if text.count(before) != 1:
        raise ValueError(
            f"Viewer changed: expected exactly one occurrence of {before!r}"
        )
    return text.replace(before, after, 1)


def adapt_viewer(index: str, app: str) -> tuple[str, str]:
    index = replace_once(index, 'href="/style.css"', 'href="/rlviz/style.css"')
    index = replace_once(index, 'src="/app.js"', 'src="/rlviz/app.js"')
    # API URLs remain root-relative internally; prefix only at the fetch boundary.
    app = replace_once(
        app, "await fetch(\n    path,", 'await fetch(\n    "/rlviz" + path,'
    )
    app = replace_once(
        app,
        'query("/media", { run, episode, camera })',
        'query("/rlviz/media", { run, episode, camera })',
    )
    return index, app


def ensure_caddy(tools: Path) -> Path:
    """Fetch the official, pinned Linux x86-64 release and verify its SHA256."""
    if os.uname().machine != "x86_64":
        raise RuntimeError("This deployment pins the Linux x86-64 Caddy release")
    tools.mkdir(parents=True, exist_ok=True)
    binary = tools / "caddy"
    # Revalidate the archive even when reusing a cached download.
    archive = tools / f"caddy_{CADDY_VERSION}_linux_amd64.tar.gz"
    if not archive.exists():
        url = (
            f"https://github.com/caddyserver/caddy/releases/download/v{CADDY_VERSION}/"
            f"caddy_{CADDY_VERSION}_linux_amd64.tar.gz"
        )
        with urlopen(url, timeout=60) as response:
            payload = response.read(100 * 1024 * 1024)
        if hashlib.sha256(payload).hexdigest() != CADDY_SHA256:
            raise RuntimeError("Caddy download checksum mismatch")
        archive.write_bytes(payload)
    payload = archive.read_bytes()
    if hashlib.sha256(payload).hexdigest() != CADDY_SHA256:
        raise RuntimeError("Cached Caddy archive checksum mismatch")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as bundle:
        member = bundle.getmember("caddy")
        if not member.isfile():
            raise RuntimeError("Caddy archive member is not a regular file")
        stream = bundle.extractfile(member)
        assert stream is not None
        binary.write_bytes(stream.read())
    binary.chmod(0o755)
    return binary


def prepare(viewer: Path) -> tuple[Path, Path]:
    destination = REPO / ".deploy"
    destination.mkdir(exist_ok=True)
    binary = ensure_caddy(destination / "tools")
    release = Path(tempfile.mkdtemp(prefix="release-", dir=destination))
    site = release / "site"
    site.mkdir()
    for name in ("index.html", "app.js", "style.css"):
        source = viewer / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Refusing nonregular viewer asset: {source}")
    index, app = adapt_viewer(
        (viewer / "index.html").read_text(), (viewer / "app.js").read_text()
    )
    frontend = site / "rlviz"
    frontend.mkdir()
    (frontend / "index.html").write_text(index)
    (frontend / "app.js").write_text(app)
    shutil.copyfile(viewer / "style.css", frontend / "style.css")
    for path in site.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    manifest = {
        "website_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "viewer_source": str(viewer),
        "viewer_sha256": {
            name: hashlib.sha256((viewer / name).read_bytes()).hexdigest()
            for name in ("index.html", "app.js", "style.css")
        },
        "caddy_version": CADDY_VERSION,
        "caddy_archive_sha256": CADDY_SHA256,
        "hostname": "rlviz.himanshusingh.ai",
    }
    (release / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    pending = destination / "prepared.next"
    if pending.is_symlink():
        pending.unlink()
    pending.symlink_to(release.name, target_is_directory=True)
    pending.replace(destination / "prepared")
    return site, binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--viewer-static", type=Path, default=DEFAULT_VIEWER)
    args = parser.parse_args()
    site, binary = prepare(args.viewer_static.resolve())
    print(f"Prepared private viewer: {site}")
    print(f"Verified Caddy: {binary}")
    print("No public listener, DNS, GitHub visibility, or running viewer was changed.")


if __name__ == "__main__":
    main()
