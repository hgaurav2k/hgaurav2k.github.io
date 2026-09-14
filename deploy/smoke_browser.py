"""Opt-in local browser smoke test against the existing real viewer.

Run with: uv run --no-project --with playwright python deploy/smoke_browser.py
Creates a disposable loopback gateway; does not install services or change DNS.
Opening an episode may request normal cached/on-demand CPU viewer scoring.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright
from prepare import REPO


def main():
    binary = REPO / ".deploy/tools/caddy"
    password = secrets.token_urlsafe(24)
    hashed = subprocess.run(
        [str(binary), "hash-password", "--bcrypt-cost", "4"],
        input=password + "\n",
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="rlviz-browser-test-") as folder:
        root = Path(folder)
        auth = root / "auth.caddy"
        auth.write_text("(rlviz_auth) {\n basic_auth {\n rlviz " + hashed + "\n }\n}\n")
        auth.chmod(0o600)
        tls_file = root / "tls.caddy"
        tls_file.write_text("(rlviz_tls) {\n}\n")
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            address = f"http://127.0.0.1:{port.getsockname()[1]}"
        environment = {
            **os.environ,
            "SITE_ADDRESS": address,
            "SITE_ROOT": str(REPO / ".deploy/prepared/site"),
            "RLVIZ_AUTH_FILE": str(auth),
            "RLVIZ_TLS_FILE": str(tls_file),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_CONFIG_HOME": str(root / "config"),
        }
        with (root / "caddy.log").open("wb") as log:
            process = subprocess.Popen(
                [str(binary), "run", "--config", str(REPO / "deploy/Caddyfile")],
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(200):
                    if process.poll() is not None:
                        raise RuntimeError((root / "caddy.log").read_text())
                    try:
                        with urlopen(address, timeout=1):
                            break
                    except HTTPError as exc:
                        if exc.code == 401:
                            break
                        raise
                    except OSError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError("Loopback gateway did not start")
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        executable_path="/usr/bin/google-chrome",
                        headless=True,
                        args=["--no-sandbox"],
                    )
                    guest = browser.new_context()
                    for path in ("/rlviz/", "/rlviz/api/runs", "/rlviz/media"):
                        assert guest.request.get(address + path).status == 401
                    guest.close()
                    context = browser.new_context(
                        http_credentials={"username": "rlviz", "password": password},
                        viewport={"width": 1440, "height": 1100},
                    )
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on(
                        "console",
                        lambda message: (
                            errors.append(message.text)
                            if message.type == "error"
                            else None
                        ),
                    )
                    response = page.goto(
                        address + "/rlviz/", wait_until="domcontentloaded"
                    )
                    assert response and response.status == 200
                    page.locator("#episode option").first.wait_for(
                        state="attached", timeout=60000
                    )
                    for _ in range(200):
                        if (
                            page.locator("#video-top").evaluate("v => v.readyState")
                            >= 2
                        ):
                            break
                        page.wait_for_timeout(100)
                    else:
                        raise AssertionError("Video did not become ready")
                    expect(page.locator("#mean-q")).not_to_have_text("—", timeout=60000)
                    assert page.locator("#error").is_hidden(), page.locator(
                        "#error"
                    ).inner_text()
                    assert not errors, errors
                    requests = page.evaluate(
                        "performance.getEntriesByType('resource').map(x => x.name)"
                    )
                    assert all(
                        "/rlviz/" in url for url in requests if url.startswith(address)
                    ), requests
                    details = {
                        "runs": page.locator("#run option").count(),
                        "episodes": page.locator("#episode option").count(),
                        "mean_q": page.locator("#mean-q").inner_text(),
                        "video_ready": page.locator("#video-top").evaluate(
                            "v => v.readyState"
                        ),
                        "browser_errors": errors,
                    }
                    screenshot = REPO / ".deploy/browser-smoke.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    print(json.dumps(details, indent=2))
                    print(f"Screenshot: {screenshot}")
                    browser.close()
            finally:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
