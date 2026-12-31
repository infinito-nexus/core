"""
Args:
    argv[1]: name of the server
    argv[2]: port on the loopback address
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVER, PORT = sys.argv[1], int(sys.argv[2])


class App(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps(
            {
                "server": SERVER,
                "headers": {key.lower(): value for key, value in self.headers.items()},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        return


ThreadingHTTPServer(("127.0.0.1", PORT), App).serve_forever()
