from __future__ import annotations

import http.client
import json
import socket
import urllib.parse


class EngineError(RuntimeError):
    """Args:
    message: what the call was and how it answered.
    status: HTTP status the engine returned, or None when it never answered.
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._path)
        self.sock = sock


class Engine:
    """
    Args:
        socket_path: filtered engine socket the socket proxy serves.
        timeout: seconds per API call.
    """

    def __init__(self, socket_path: str, timeout: float):
        self.socket_path = socket_path
        self.timeout = timeout

    def connection(self, timeout: float) -> http.client.HTTPConnection:
        """
        Args:
            timeout: seconds the call may take.

        Returns:
            A connection of its own for one call.
        """
        return _UnixConnection(self.socket_path, timeout)

    def headers(self) -> dict[str, str]:
        """
        Returns:
            The headers every call carries.
        """
        return {}

    def call(
        self, method, path, body=None, query=None, expect=(200, 201, 204), timeout=None
    ):
        """Return the engine's decoded JSON answer, its text when it is not
        JSON, or None when it is empty.

        Args:
            method: the HTTP verb.
            path: the API path, without a version prefix.
            body: the JSON body, None for none.
            query: the query parameters, None for none.
            expect: statuses that count as success; the default covers the
                engine's 200 read, 201 create and 204 action answers.
            timeout: seconds this call may take, None for the client's own.

        Raises:
            EngineError: the socket failed, the answer broke off or was not
                HTTP, or the status is not in ``expect``.
        """
        target = f"{path}?{urllib.parse.urlencode(query)}" if query else path
        data = json.dumps(body).encode() if body is not None else None
        headers = self.headers()
        if data is not None:
            headers["Content-Type"] = "application/json"
        connection = self.connection(timeout or self.timeout)
        try:
            connection.request(method, target, body=data, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            status = response.status
        except (OSError, http.client.HTTPException) as error:
            raise EngineError(f"{method} {path} failed: {error}") from error
        finally:
            connection.close()
        if status not in expect:
            raise EngineError(f"{method} {path} -> {status}: {raw[:400]!r}", status)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return raw.decode(errors="replace")
