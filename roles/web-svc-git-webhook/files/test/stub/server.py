import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def handler(answer):
    """
    Args:
        answer: maps a GET request path to ``(status, payload, headers)``.

    Returns:
        A request handler class answering every GET with the JSON payload.
    """

    class Stub(BaseHTTPRequestHandler):
        def do_GET(self):
            status, payload, headers = answer(self.path)
            body = json.dumps(payload).encode()
            self.send_response(status)
            for name, value in {
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                **headers,
            }.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    return Stub


def serve(answer, address):
    """
    Args:
        answer: see ``handler``.
        address: the ``(host, port)`` to listen on.
    """
    ThreadingHTTPServer(address, handler(answer)).serve_forever()


def serve_on_free_port(answer, port_file):
    """
    Args:
        answer: see ``handler``.
        port_file: the file the port, picked by the kernel on the loopback, is written to once the stub listens.
    """
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler(answer))
    Path(port_file).write_text(str(server.server_address[1]), encoding="utf-8")
    server.serve_forever()
