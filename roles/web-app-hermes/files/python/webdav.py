from __future__ import annotations

import base64
import urllib.error
import urllib.request


class VaultError(Exception):
    pass


class WebDav:
    def __init__(self, url: str, folders: list, user: str, password: str) -> None:
        self.url = url
        self.folders = folders
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self._auth = f"Basic {token}"

    def _request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict | None = None,
    ) -> tuple[int, dict, bytes]:
        request = urllib.request.Request(url, data=body, method=method)  # noqa: S310 - the URL is the configured Nextcloud endpoint, never agent input
        request.add_header("Authorization", self._auth)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - the URL is the configured Nextcloud endpoint, never agent input
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers or {}), b""
        except urllib.error.URLError as error:
            raise VaultError(f"{method} {url} failed: {error.reason}") from None

    def get(self) -> tuple[bytes | None, str | None]:
        """Returns:
            The database and its ETag; ``(None, None)`` while it does not
            exist. The ETag is None when the server sends none.

        Raises:
            VaultError: the server answers anything but 200 or 404.
        """
        status, headers, body = self._request("GET", self.url)
        if status == 404:
            return None, None
        if status != 200:
            raise VaultError(f"GET of the database answered HTTP {status}")
        return body, {name.lower(): value for name, value in headers.items()}.get(
            "etag"
        )

    def put(self, body: bytes, etag: str) -> bool:
        """Args:
            body: the database to upload.
            etag: the ETag the upload must still match.

        Returns:
            True once stored, False when the database changed since ``etag``.

        Raises:
            VaultError: the server answers anything but success or 412.
        """
        return self._stored(
            "PUT", self._request("PUT", self.url, body, {"If-Match": etag})[0]
        )

    def create(self, body: bytes) -> bool:
        """Args:
            body: the new database.

        Returns:
            True once created, False when a database already exists there.

        Raises:
            VaultError: the server refuses a folder or the upload.
        """
        for folder in self.folders:
            status = self._request("MKCOL", folder)[0]
            if status not in (201, 405):
                raise VaultError(f"MKCOL of {folder} answered HTTP {status}")
        return self._stored(
            "PUT", self._request("PUT", self.url, body, {"If-None-Match": "*"})[0]
        )

    @staticmethod
    def _stored(method: str, status: int) -> bool:
        if status == 412:
            return False
        if status not in (200, 201, 204):
            raise VaultError(f"{method} of the database answered HTTP {status}")
        return True
