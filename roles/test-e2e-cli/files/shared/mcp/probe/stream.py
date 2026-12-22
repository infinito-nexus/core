from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .verdict import reject

SESSION_TIMEOUT = 20


class SseSession:
    """One open SSE stream plus the message endpoint it announced.

    The stream is the response channel and the announced endpoint is the
    request channel, so a call means: post to the endpoint, then read the
    matching id off the stream that is already open. A reader thread is what
    keeps the two from deadlocking, since the response to a POST can arrive on
    the stream before the POST itself returns.
    """

    def __init__(self, url, authorization):
        self.url = url
        self.authorization = authorization
        self.endpoint = None
        self.status = 0
        self.content_type = ""
        self.error = None
        self._messages = queue.Queue()
        self._announced = threading.Event()
        self._response = None
        self._reader = threading.Thread(target=self._read, daemon=True)

    def open(self):
        """Start the stream and wait for its endpoint announcement."""
        self._reader.start()
        self._announced.wait(SESSION_TIMEOUT)
        return self

    def _read(self):
        request = urllib.request.Request(self.url, method="GET")  # noqa: S310 fixed internal http origin
        request.add_header("Accept", "text/event-stream")
        if self.authorization:
            request.add_header("Authorization", self.authorization)
        try:
            self._response = urllib.request.urlopen(request, timeout=SESSION_TIMEOUT)  # noqa: S310 fixed internal http origin
        except urllib.error.HTTPError as error:
            self.status, self.error = error.code, error
            self._announced.set()
            return
        except OSError as error:
            self.error = error
            self._announced.set()
            return

        self.status = self._response.status
        self.content_type = self._response.headers.get("Content-Type", "")
        event = None
        try:
            with contextlib.suppress(OSError, ValueError):
                for raw in self._response:
                    line = raw.decode(errors="replace").rstrip("\r\n")
                    if line.startswith("event:"):
                        event = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        data = line.split(":", 1)[1].strip()
                        if event == "endpoint":
                            self.endpoint = urllib.parse.urljoin(self.url, data)
                            self._announced.set()
                        else:
                            self._messages.put(data)
                    elif not line:
                        event = None
        finally:
            self._announced.set()

    def call(self, method, params=None, request_id=1):
        """Post one JSON-RPC request and return the matching stream response.

        Args:
            method: MCP method name.
            params: method params, or None.
            request_id: JSON-RPC id to match the streamed response against.
        """
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        request = urllib.request.Request(  # noqa: S310 fixed internal http origin
            self.endpoint, data=json.dumps(payload).encode(), method="POST"
        )
        request.add_header("Content-Type", "application/json")
        if self.authorization:
            request.add_header("Authorization", self.authorization)
        with urllib.request.urlopen(request, timeout=SESSION_TIMEOUT):  # noqa: S310 fixed internal http origin
            pass

        deadline = time.monotonic() + SESSION_TIMEOUT
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                reject(f"{method} got no response on the stream")
            try:
                parsed = json.loads(self._messages.get(timeout=remaining))
            except queue.Empty:
                reject(f"{method} got no response on the stream")
            if parsed.get("id") == request_id:
                return parsed
