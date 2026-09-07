"""Exercise the real Caddy gateway on loopback with a disposable backend."""

from __future__ import annotations

import base64
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from install import DOMAIN, validate_certificate
from prepare import (
    DEFAULT_VIEWER,
    REPO,
    adapt_viewer,
    replace_once,
)


class ExportTests(unittest.TestCase):
    def test_only_private_frontend_is_exported(self):
        site = REPO / ".deploy/prepared/site"
        self.assertEqual(
            {str(path.relative_to(site)) for path in site.rglob("*") if path.is_file()},
            {"rlviz/index.html", "rlviz/app.js", "rlviz/style.css"},
        )

    def test_public_redirect_contains_no_viewer(self):
        redirect = (REPO / "rlviz/index.html").read_text()
        self.assertIn("https://rlviz.himanshusingh.ai/rlviz/", redirect)
        self.assertIn("window.location.hash", redirect)
        self.assertIn("window.location.search", redirect)
        self.assertNotIn("/api/", redirect)
        self.assertNotIn("app.js", redirect)
        self.assertIn("  - deploy", (REPO / "_config.yml").read_text())

    def test_public_redirect_preserves_selection_without_open_redirect(self):
        script = """
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync('rlviz/index.html', 'utf8');
const code = html.match(/<script>([\\s\\S]*?)<\\/script>/)[1];
let result;
const location = {
  search: '?run=a%2Fb&next=https://other.example/',
  hash: '#episode=2&step=37',
  replace: value => { result = value; },
};
vm.runInNewContext(code, { URL, window: { location } });
const destination = new URL(result);
assert.equal(destination.origin, 'https://rlviz.himanshusingh.ai');
assert.equal(destination.pathname, '/rlviz/');
assert.equal(destination.search, location.search);
assert.equal(destination.hash, location.hash);
"""
        subprocess.run(["node", "-e", script], cwd=REPO, check=True)

    def test_fail_closed_when_viewer_changes(self):
        for text in ("missing", "expected expected"):
            with self.assertRaises(ValueError):
                replace_once(text, "expected", "replacement")

    def test_exact_path_adaptation(self):
        index, app = adapt_viewer(
            (DEFAULT_VIEWER / "index.html").read_text(),
            (DEFAULT_VIEWER / "app.js").read_text(),
        )
        self.assertIn('href="/rlviz/style.css"', index)
        self.assertIn('src="/rlviz/app.js"', index)
        self.assertIn('"/rlviz" + path,', app)
        self.assertIn('query("/rlviz/media",', app)
        self.assertNotIn('query("/media",', app)

    def test_export_contains_no_metadata_or_archives(self):
        public = REPO / ".deploy/prepared/site"
        for path in public.rglob("*"):
            self.assertFalse(path.is_symlink())
            self.assertFalse(
                any(p.startswith(".") for p in path.relative_to(public).parts)
            )
            self.assertNotIn(path.suffix, (".pt", ".npz", ".caddy", ".py"))

    def test_service_syntax(self):
        with tempfile.TemporaryDirectory(prefix="rlviz-unit-test-") as folder:
            unit = Path(folder) / "rlviz-web.service"
            unit.write_text(
                (REPO / "deploy/rlviz-web.service")
                .read_text()
                .replace(
                    "/usr/local/lib/rlviz-web/caddy", str(REPO / ".deploy/tools/caddy")
                )
            )
            subprocess.run(
                ["systemd-analyze", "verify", str(unit)],
                check=True,
                capture_output=True,
            )


class CertificateTests(unittest.TestCase):
    def test_missing_certificate_rejected(self):
        with (
            tempfile.TemporaryDirectory(prefix="rlviz-cert-test-") as folder,
            self.assertRaisesRegex(SystemExit, "DNS verification"),
        ):
            validate_certificate(Path(folder))

    def test_untrusted_self_signed_certificate_rejected(self):
        with tempfile.TemporaryDirectory(prefix="rlviz-cert-test-") as folder:
            directory = Path(folder)
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "ec",
                    "-pkeyopt",
                    "ec_paramgen_curve:prime256v1",
                    "-nodes",
                    "-keyout",
                    str(directory / "privkey.pem"),
                    "-out",
                    str(directory / "fullchain.pem"),
                    "-days",
                    "30",
                    "-subj",
                    f"/CN={DOMAIN}",
                    "-addext",
                    f"subjectAltName=DNS:{DOMAIN}",
                ],
                check=True,
                capture_output=True,
            )
            with self.assertRaises(subprocess.CalledProcessError):
                validate_certificate(directory)

    def test_mismatched_key_rejected_after_chain_and_expiry_checks(self):
        with tempfile.TemporaryDirectory(prefix="rlviz-cert-test-") as folder:
            directory = Path(folder)
            (directory / "fullchain.pem").write_text("test-certificate")
            (directory / "privkey.pem").write_text("test-private-key")
            with (
                patch("install.subprocess.run") as checked,
                patch("install.subprocess.check_output", side_effect=[b"a", b"b"]),
                self.assertRaisesRegex(SystemExit, "do not match"),
            ):
                validate_certificate(directory)
            verification = checked.call_args_list[0].args[0]
            self.assertIn("-verify_hostname", verification)
            self.assertIn(DOMAIN, verification)
            self.assertIn("-CApath", verification)
            self.assertIn("-checkend", checked.call_args_list[1].args[0])


class Backend(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path.startswith("/media"):
            self.send_response(206)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Range", "bytes 0-3/100")
            payload = b"test"
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            payload = json.dumps(
                {
                    "path": self.path,
                    "host": self.headers.get("Host"),
                    "authorization": self.headers.get("Authorization"),
                    "cookie": self.headers.get("Cookie"),
                }
            ).encode()
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    do_HEAD = do_GET

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            self.send_error(403)
            return
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.do_GET()


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="rlviz-gateway-test-")
        cls.root = Path(cls.temporary.name)
        cls.backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        cls.thread = threading.Thread(target=cls.backend.serve_forever, daemon=True)
        cls.thread.start()
        cls.password = secrets.token_urlsafe(24)
        binary = REPO / ".deploy/tools/caddy"
        hashed = subprocess.run(
            [str(binary), "hash-password", "--bcrypt-cost", "4"],
            input=cls.password + "\n",
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        cls.auth_file = cls.root / "auth.caddy"
        cls.auth_file.write_text(
            "(rlviz_auth) {\n basic_auth {\n rlviz " + hashed + "\n }\n}\n"
        )
        cls.auth_file.chmod(0o600)
        cls.tls_file = cls.root / "tls.caddy"
        cls.tls_file.write_text("(rlviz_tls) {\n}\n")
        cls.config = cls.root / "Caddyfile"
        cls.config.write_text(
            (REPO / "deploy/Caddyfile")
            .read_text()
            .replace("127.0.0.1:8095", f"127.0.0.1:{cls.backend.server_port}")
        )
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            cls.port = port.getsockname()[1]
        cls.address = f"http://127.0.0.1:{cls.port}"
        cls.environment = {
            **os.environ,
            "SITE_ADDRESS": cls.address,
            "SITE_ROOT": str(REPO / ".deploy/prepared/site"),
            "RLVIZ_AUTH_FILE": str(cls.auth_file),
            "RLVIZ_TLS_FILE": str(cls.tls_file),
            "XDG_DATA_HOME": str(cls.root / "data"),
            "XDG_CONFIG_HOME": str(cls.root / "config"),
        }
        cls.log = (cls.root / "caddy.log").open("wb")
        cls.process = subprocess.Popen(
            [str(binary), "run", "--config", str(cls.config), "--adapter", "caddyfile"],
            env=cls.environment,
            stdin=subprocess.DEVNULL,
            stdout=cls.log,
            stderr=cls.log,
        )
        for _ in range(200):
            if cls.process.poll() is not None:
                cls.log.flush()
                raise RuntimeError((cls.root / "caddy.log").read_text())
            try:
                with urlopen(cls.address, timeout=1) as response:
                    if response.status == 200:
                        break
            except HTTPError as exc:
                if exc.code == 401:
                    break
                raise
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("Gateway did not start")

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=10)
        cls.backend.shutdown()
        cls.backend.server_close()
        cls.thread.join(timeout=2)
        cls.log.close()
        cls.temporary.cleanup()

    def request(
        self, path, *, authenticated=False, headers=None, data=None, method=None
    ):
        merged = dict(headers or {})
        if authenticated:
            merged["Authorization"] = (
                "Basic "
                + base64.b64encode(("rlviz:" + self.password).encode()).decode()
            )
        request = Request(self.address + path, headers=merged, data=data, method=method)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, response.headers, response.read()

    def test_root_is_private_and_redirects_after_login(self):
        self.assertEqual(self.request("/")[0], 401)
        status, _, body = self.request("/", authenticated=True)
        self.assertEqual(status, 200)
        self.assertIn(b"/rlviz/app.js", body)

    def test_production_domains_and_tls_config(self):
        environment = dict(self.environment)
        environment.pop("SITE_ADDRESS")
        environment["RLVIZ_TLS_FILE"] = str(REPO / "deploy/tls.caddy")
        environment["CREDENTIALS_DIRECTORY"] = str(self.root)
        result = subprocess.run(
            [str(REPO / ".deploy/tools/caddy"), "adapt", "--config", str(self.config)],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )
        config = json.loads(result.stdout)
        server = next(iter(config["apps"]["http"]["servers"].values()))
        self.assertEqual(server["listen"], [":443"])
        self.assertEqual(
            server["routes"][0]["match"][0]["host"], ["rlviz.himanshusingh.ai"]
        )
        self.assertNotIn("www.himanshusingh.ai", result.stdout)
        pair = config["apps"]["tls"]["certificates"]["load_files"][0]
        self.assertEqual(pair["certificate"], str(self.root / "fullchain.pem"))
        self.assertEqual(pair["key"], str(self.root / "privkey.pem"))
        self.assertTrue(config["admin"]["disabled"])

    def test_every_private_route_requires_password(self):
        for path in (
            "/",
            "/rlviz",
            "/rlviz/",
            "/rlviz/index.html",
            "/rlviz/app.js",
            "/rlviz/style.css",
            "/rlviz/api/runs",
            "/rlviz/api/rank",
            "/rlviz/api/jobs/id",
            "/rlviz/api/rank/jobs/id",
            "/rlviz/media?camera=top",
        ):
            with self.subTest(path=path):
                status, headers, _ = self.request(path)
                self.assertEqual(status, 401)
                self.assertIn("WWW-Authenticate", headers)

    def test_wrong_password_rejected(self):
        status, _, _ = self.request(
            "/rlviz/", headers={"Authorization": "Basic cmx2aXo6d3Jvbmc="}
        )
        self.assertEqual(status, 401)

    def test_head_is_authenticated(self):
        self.assertEqual(self.request("/rlviz/media", method="HEAD")[0], 401)

    def test_post_is_authenticated(self):
        self.assertEqual(self.request("/rlviz/api/score", data=b"{}")[0], 401)

    def test_encoded_paths_do_not_bypass_authentication(self):
        for path in (
            "/%72lviz/app.js",
            "/rlviz%2fapi/runs",
            "/x/../rlviz/app.js",
            "/x/%2e%2e/rlviz/app.js",
            "//rlviz/app.js",
        ):
            with self.subTest(path=path):
                self.assertIn(self.request(path)[0], (400, 401, 404))

    def test_authenticated_viewer_and_security_headers(self):
        status, headers, body = self.request("/rlviz/", authenticated=True)
        self.assertEqual(status, 200)
        self.assertIn(b"/rlviz/app.js", body)
        self.assertEqual(headers["Cache-Control"], "private, no-store")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_authenticated_bare_path_redirects(self):
        self.assertEqual(self.request("/rlviz", authenticated=True)[0], 200)

    def test_api_prefix_query_host_and_credential_stripping(self):
        status, headers, body = self.request(
            "/rlviz/api/runs?run=a%2Fb",
            authenticated=True,
            headers={"Cookie": "private=value"},
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["path"], "/api/runs?run=a%2Fb")
        self.assertEqual(data["host"], f"127.0.0.1:{self.port}")
        self.assertIsNone(data["authorization"])
        self.assertIsNone(data["cookie"])
        self.assertEqual(headers["Cache-Control"], "private, no-store")

    def test_video_range_preserved_and_not_cached(self):
        status, headers, body = self.request(
            "/rlviz/media?camera=top",
            authenticated=True,
            headers={"Range": "bytes=0-3"},
        )
        self.assertEqual(status, 206)
        self.assertEqual(headers["Content-Range"], "bytes 0-3/100")
        self.assertEqual(headers["Cache-Control"], "private, no-store")
        self.assertEqual(body, b"test")

    def test_same_origin_post_works(self):
        self.assertEqual(
            self.request(
                "/rlviz/api/score",
                authenticated=True,
                headers={"Origin": self.address},
                data=b"{}",
            )[0],
            200,
        )

    def test_cross_origin_post_still_rejected(self):
        self.assertEqual(
            self.request(
                "/rlviz/api/score",
                authenticated=True,
                headers={"Origin": "https://other.example"},
                data=b"{}",
            )[0],
            403,
        )

    def test_metadata_archives_and_unprefixed_apis_not_published(self):
        for path in (
            "/.git/config",
            "/deploy/Caddyfile",
            "/.deploy/prepared/manifest.json",
            "/auth.caddy",
            "/api/runs",
            "/media",
            "/real-ogpo-data/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 401)
                self.assertEqual(self.request(path, authenticated=True)[0], 404)


if __name__ == "__main__":
    unittest.main()
