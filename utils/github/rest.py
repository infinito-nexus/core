from __future__ import annotations

import json
from dataclasses import dataclass

import requests

API = "https://api.github.com"
HEADERS: dict[str, str] = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
HTTPError = requests.HTTPError


@dataclass(frozen=True)
class Rest:
    """
    Args:
        token: the bearer token every request carries; empty sends none,
            which reads public data only.
        timeout: seconds one request may take.
    """

    token: str
    timeout: int

    def _send(self, method: str, url: str, body: object) -> bytes:
        headers = dict(HEADERS)
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        target = url if url.startswith("https://") else f"{API}/{url.lstrip('/')}"
        response = requests.request(
            method, target, headers=headers, json=body, timeout=self.timeout
        )
        response.raise_for_status()
        return response.content

    def get(self, path: str) -> object:
        """
        Args:
            path: an API path such as ``repos/<owner>/<repo>``.

        Returns:
            The decoded JSON answer.

        Raises:
            HTTPError: GitHub answered with an error status.
        """
        return json.loads(self._send("GET", path, None))

    def download(self, url: str) -> bytes:
        """
        Args:
            url: an API path or an absolute https URL.

        Returns:
            The raw body, following redirects.
        """
        return self._send("GET", url, None)

    def post(self, path: str, body: object) -> object:
        """
        Args:
            path: an API path.
            body: the JSON body.

        Returns:
            The decoded JSON answer; ``None`` when GitHub answers without a
            body, as a dispatch does.
        """
        raw = self._send("POST", path, body)
        return json.loads(raw) if raw else None
