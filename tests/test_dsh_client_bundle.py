"""What `refresh_live.sh` claims about the desk's client bundle is tested here.

The check exists because "an install reported success" has twice not meant "the
desk serves the new build" (#709, #731). dsh keeps moving where the answer can
be read — 0.1.2 removed the per-plugin URL, 0.3.0-rc.1 removed the
unauthenticated graph — so the probe is driven against a fake desk: an
unauthenticated shell that answers 401, a pairing token that sets a session
cookie, and a boot graph naming the one revisioned URL the browser would fetch.
Each assertion maps to what an operator does with the exit code.
"""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "ops" / "host" / "dsh_client_bundle.py"

BUNDLE = b"export const marker = 'checkout build';\n"
TRAILER = b";\n//# sourceMappingURL=??clawock-dsh/client.js.map&rev=rev1\n"


def _shell(rows):
    graph = {"rev": "graph-rev", "entries": rows, "batches": []}
    return (
        "<!doctype html><script>globalThis[\"__DSH_BOOT__\"] = "
        + json.dumps(graph)
        + ";</script>"
    ).encode()


class Desk:
    """A desk whose shell needs a session and whose graph names one bundle URL."""

    def __init__(self):
        self.rows = [{
            "id": "clawock-dsh",
            "url": "plugins/??clawock-dsh/client.js&rev=rev1",
            "rev": "rev1",
        }]
        self.served = BUNDLE + TRAILER
        self.bundle_status = 200
        self.token = "tok"
        desk = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path == f"/?token={desk.token}":
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.send_header("Set-Cookie", "session=ok; Path=/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if "session=ok" not in (self.headers.get("Cookie") or ""):
                    self.send_response(401)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/":
                    body = _shell(desk.rows)
                elif self.path == "/plugins/??clawock-dsh/client.js&rev=rev1":
                    if desk.bundle_status == 200:
                        body = desk.served
                    else:
                        self.send_response(desk.bundle_status)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def desk():
    with Desk() as fake:
        yield fake


def _login_url(tmp_path, base, token="tok"):
    path = tmp_path / "login-url"
    path.write_text(f"#!/bin/sh\nprintf '%s\\n' '{base}/?token={token}'\n")
    path.chmod(0o755)
    return path


def _probe(tmp_path, desk, bundle, attempts=1):
    checkout = tmp_path / "client.js"
    checkout.write_bytes(bundle)
    return subprocess.run(
        [sys.executable, str(PROBE),
         "--bundle", str(checkout),
         "--base-url", desk.base,
         "--login-url", str(_login_url(tmp_path, desk.base)),
         "--attempts", str(attempts),
         "--retry-delay", "0"],
        capture_output=True, text=True,
    )


def test_it_agrees_when_the_desk_serves_the_checkout_bundle(desk, tmp_path):
    done = _probe(tmp_path, desk, BUNDLE)
    assert done.returncode == 0, done.stderr
    assert "dsh serves the checkout's client bundle" in done.stdout


def test_another_build_is_not_called_serving(desk, tmp_path):
    done = _probe(tmp_path, desk, b"export const marker = 'older build';\n")
    assert done.returncode == 1
    assert "dsh is NOT serving" in done.stderr


def test_a_missing_graph_row_is_unverifiable_not_a_mismatch(desk, tmp_path):
    desk.rows = [{"id": "other-plugin", "url": "plugins/??other/client.js&rev=x", "rev": "x"}]
    done = _probe(tmp_path, desk, BUNDLE)
    assert done.returncode == 2
    assert "no clawock-dsh row" in done.stderr


def test_an_unreachable_bundle_url_is_not_called_serving(desk, tmp_path):
    desk.bundle_status = 404
    done = _probe(tmp_path, desk, BUNDLE)
    assert done.returncode == 1
    assert "answered HTTP 404" in done.stderr


def test_no_pairing_helper_is_unverifiable(desk, tmp_path):
    checkout = tmp_path / "client.js"
    checkout.write_bytes(BUNDLE)
    done = subprocess.run(
        [sys.executable, str(PROBE),
         "--bundle", str(checkout),
         "--base-url", desk.base,
         "--login-url", str(tmp_path / "absent"),
         "--attempts", "1", "--retry-delay", "0"],
        capture_output=True, text=True,
    )
    assert done.returncode == 2
    assert "no pairing-URL helper" in done.stderr


def test_a_dead_listener_is_unverifiable(tmp_path):
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    checkout = tmp_path / "client.js"
    checkout.write_bytes(BUNDLE)
    done = subprocess.run(
        [sys.executable, str(PROBE),
         "--bundle", str(checkout),
         "--base-url", f"http://127.0.0.1:{port}",
         "--login-url", str(_login_url(tmp_path, f"http://127.0.0.1:{port}")),
         "--attempts", "1", "--retry-delay", "0"],
        capture_output=True, text=True,
    )
    assert done.returncode == 2
    assert "unreachable" in done.stderr
