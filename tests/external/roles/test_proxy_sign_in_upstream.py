# covers: utils/networks/proxy.py roles/svc-prx-openresty/meta/services.yml
"""External: runs the OpenResty image that svc-prx-openresty pins on Docker Hub."""

from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.utils.openresty import CONFIGURATION, Proxy, Request
from utils.networks.proxy import render_proxy_pass

from .test_proxy_access_line import ProxyCase

APP = 200
GATE = 202


def server(status: int) -> ThreadingHTTPServer:
    """
    Args:
        status: what it answers to every request.

    Returns:
        A web server that runs until its shutdown.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    return running


def configuration(app: str, gate: str) -> str:
    """
    Args:
        app: the ``host:port`` of an application in a swarm.
        gate: the ``host:port`` of its sign-in service.

    Returns:
        An nginx configuration that asks the gate before it serves the app.
    """
    return f"""
error_log /dev/stderr;
events {{}}
http {{
  access_log /dev/stdout;
  server {{
    listen 80;
    location / {{
      auth_request /oauth2/auth;
      {render_proxy_pass(app, "swarm")}
    }}
    location = /oauth2/auth {{
      internal;
      {render_proxy_pass(gate, "swarm", tail="oauth2")}
    }}
  }}
}}
"""


class TestSignInUpstream(ProxyCase, unittest.TestCase):
    def test_a_signed_in_request_reaches_the_app_itself(self) -> None:
        servers = [server(APP), server(GATE)]
        for running in servers:
            self.addCleanup(running.server_close)
            self.addCleanup(running.shutdown)
        app, gate = (f"127.0.0.1:{running.server_port}" for running in servers)
        proxy = Proxy({CONFIGURATION: configuration(app, gate)})
        self.addCleanup(proxy.close)
        with proxy:
            self.assertEqual(proxy.send(Request("app.test", tls=False), "test"), APP)


if __name__ == "__main__":
    unittest.main()
