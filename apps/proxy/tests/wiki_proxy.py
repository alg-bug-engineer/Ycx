# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Run python3 apps/proxy/tests/wiki_proxy.py using only cached Docker images and container loopback."""

import hashlib
import subprocess
import sys
import threading
import uuid
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DOCKER = ["docker"]
CADDY = "caddy:2.11.4-alpine"
PYTHON = "python:3.11-slim-bookworm"
MIB = 1024 * 1024
BASE = "/api/v1/workspaces/demo/"
PREVIEW = BASE + "wiki-apps/preview/"
FILES = BASE + "projects/p/pages/doc/wiki-files/"
RUNNER = "/wiki-runner.html"


class Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        size = int(self.headers.get("Content-Length", 0))
        remaining = size
        while remaining:
            chunk = self.rfile.read(min(remaining, 65536))
            if not chunk:
                return
            remaining -= len(chunk)
        self.send_response(204)
        self.send_header("X-Received", str(size))
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *args):
        pass


def request(method, path, expected, size=None, *, headers_only=False):
    conn = HTTPConnection("127.0.0.1", 9080, timeout=10)
    try:
        conn.putrequest(method, path)
        if size is not None:
            conn.putheader("Content-Length", str(size))
        if headers_only:
            conn.putheader("Expect", "100-continue")
        conn.endheaders()
        if size and not headers_only:
            chunk = bytes(65536)
            for offset in range(0, size, len(chunk)):
                conn.send(chunk[: size - offset])
        response = conn.getresponse()
        assert response.status == expected, (method, path, size, response.status, expected)
        if expected == 204:
            assert response.getheader("X-Received") == str(size or 0)
        return response.headers, response.read()
    finally:
        conn.close()


def probe(config, ancestor, digest):
    if config == "wiki-preview":
        headers, body = request("GET", RUNNER, 200)
        assert hashlib.sha256(body).hexdigest() == digest
        assert f"frame-ancestors {ancestor};" in headers["Content-Security-Policy"]
        assert "default-src 'none'" in headers["Content-Security-Policy"]
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert request("HEAD", RUNNER, 200)[1] == b""
        for method in ("POST", "PUT", "DELETE", "OPTIONS"):
            request(method, RUNNER, 404, 0)
        for path in ("/", PREVIEW, FILES, "/other.html"):
            request("GET", path, 404)
        return

    port = {"ce": 8000, "aio.ce": 3004}[config]
    server = ThreadingHTTPServer(("127.0.0.1", port), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for path, limit in ((PREVIEW, 17), (FILES, 101), (BASE + "wiki-apps/ask/", 5), (FILES + "other/", 5)):
        request("GET", path, 204)  # No Content-Length
        request("POST", path, 204, limit * MIB)
        # Wiki uploads must be rejected before any body bytes are forwarded.
        request("POST", path, 413, limit * MIB + 1, headers_only=limit != 5)


def run(config, ancestor=""):
    script = Path(__file__).resolve()
    proxy = script.parents[1]
    runner = proxy.parent / "web/public/wiki-runner.html"
    digest = hashlib.sha256(runner.read_bytes()).hexdigest()
    name = f"wiki-proxy-test-{uuid.uuid4().hex[:12]}"
    client = name + "-client"
    docker_run = [*DOCKER, "run", "--pull=never", "--rm"]
    options = [
        "-d",
        f"--name={name}",
        "--network=none",
        "--add-host=api:127.0.0.1",
        "--env=SITE_ADDRESS=:9080",
        "--env=WIKI_PREVIEW_SITE=:9080",
        f"--env=FILE_SIZE_LIMIT={5 * MIB}",
        "--env=BUCKET_NAME=uploads",
        f"--volume={proxy}/Caddyfile.{config}:/etc/caddy/Caddyfile:ro",
        f"--volume={runner}:/srv/wiki-runner.html:ro",
    ]
    if ancestor:
        options.extend(["-e", f"WIKI_FRAME_ANCESTOR={ancestor}"])
    try:
        subprocess.run([*docker_run, *options, CADDY], check=True, stdout=subprocess.DEVNULL)
        # The client and mock API share only Caddy's isolated loopback. No host ports.
        command = [*docker_run, "-i", "--name", client, "--network", f"container:{name}", PYTHON]
        args = ["python", "-", config, ancestor or "'none'", digest]
        subprocess.run([*command, *args], input=script.read_bytes(), check=True, timeout=45)
        print(f"PASS Caddyfile.{config} {ancestor}".rstrip(), flush=True)
    except Exception:
        subprocess.run([*DOCKER, "logs", "--tail", "10", name])
        raise
    finally:
        subprocess.run([*DOCKER, "rm", "-f", client, name], capture_output=True)


if __name__ == "__main__":
    if sys.argv[0] == "-":
        probe(*sys.argv[1:])
    else:
        subprocess.run([*DOCKER, "image", "inspect", CADDY, PYTHON, "--format", "{{json .RepoTags}}"], check=True)
        run("ce")
        run("aio.ce")
        run("wiki-preview")
        run("wiki-preview", "https://plane.test")
