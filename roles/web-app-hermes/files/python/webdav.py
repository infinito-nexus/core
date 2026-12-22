from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request

SHARES_API = "ocs/v2.php/apps/files_sharing/api/v1/shares"
PUBLIC_LINK = 3
UPLOAD_ONLY = 4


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

    def share_upload(self, base_url: str, path: str, password: str) -> tuple[str, str]:
        """Args:
            base_url: the Nextcloud base URL.
            path: the folder to share, relative to the user's files.
            password: the password the link asks for.

        Returns:
            The share id and the public link.

        Raises:
            VaultError: the server refuses the share; the error names the
                path and the status only, never the password or the link.
        """
        status, _, body = self._request(
            "POST",
            f"{base_url.rstrip('/')}/{SHARES_API}",
            urllib.parse.urlencode(
                {
                    "path": path,
                    "shareType": PUBLIC_LINK,
                    "permissions": UPLOAD_ONLY,
                    "password": password,
                }
            ).encode(),
            {
                "OCS-APIRequest": "true",
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            data = json.loads(body)["ocs"]["data"]
            share = str(data["id"]), str(data["url"])
        except (ValueError, KeyError, TypeError):
            share = None
        if status != 200 or share is None:
            raise VaultError(f"sharing {path} answered HTTP {status}")
        return share

    def unshare(self, base_url: str, share: str) -> None:
        """Args:
            base_url: the Nextcloud base URL.
            share: the share id ``share_upload`` returned.

        Raises:
            VaultError: the server keeps the share.
        """
        status = self._request(
            "DELETE",
            f"{base_url.rstrip('/')}/{SHARES_API}/{share}",
            headers={"OCS-APIRequest": "true", "Accept": "application/json"},
        )[0]
        if status != 200:
            raise VaultError(f"revoking share {share} answered HTTP {status}")

    @staticmethod
    def _stored(method: str, status: int) -> bool:
        if status == 412:
            return False
        if status not in (200, 201, 204):
            raise VaultError(f"{method} of the database answered HTTP {status}")
        return True
