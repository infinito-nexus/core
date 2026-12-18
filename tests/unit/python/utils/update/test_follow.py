# covers: meta/distros.yml
from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import unittest
import unittest.mock
import urllib.error
import urllib.response
from email.message import Message

from utils.docker import registry
from utils.update.follow import followed_tags, tag_digest

UBUNTU = {
    "latest": "sha256:lts",
    "26.04": "sha256:lts",
    "26.10": "sha256:interim",
    "rolling": "sha256:interim",
}
FEDORA = {
    "latest": "sha256:45",
    "44": "sha256:44",
    "45": "sha256:45",
    "46": "sha256:rawhide",
    "rawhide": "sha256:rawhide",
}


HERMES = {
    "stable": "sha256:semver",
    "v1.0.6": "sha256:semver",
    "v1.0.7": "sha256:semver",
    "v2026.9.24": "sha256:calver",
}


def _digests(table: dict[str, str]):
    return lambda _image, tag: table[tag]


class TestFollowedTags(unittest.TestCase):
    def test_ubuntu_on_the_lts_gets_no_interim_release(self) -> None:
        with unittest.mock.patch("utils.update.follow.tag_digest", _digests(UBUNTU)):
            found = followed_tags("ubuntu", list(UBUNTU), {"follow": "latest"}, "26.04")
        self.assertEqual(found, [])

    def test_fedora_moves_to_the_stable_release_not_rawhide(self) -> None:
        with unittest.mock.patch("utils.update.follow.tag_digest", _digests(FEDORA)):
            found = followed_tags("fedora", list(FEDORA), {"follow": "latest"}, "44")
        self.assertEqual(found, ["45"])

    def test_a_semver_pin_ignores_a_date_versioned_tag_of_another_line(self) -> None:
        with unittest.mock.patch("utils.update.follow.tag_digest", _digests(HERMES)):
            found = followed_tags(
                "nousresearch/hermes-agent",
                list(HERMES),
                {"follow": "stable"},
                "v1.0.6",
            )
        self.assertEqual(found, ["v1.0.7"])

    def test_an_entity_without_follow_keeps_every_tag(self) -> None:
        tags = list(FEDORA)
        self.assertEqual(followed_tags("fedora", tags, {"version": "44"}, "44"), tags)
        self.assertEqual(followed_tags("fedora", tags, None, "44"), tags)

    def test_an_unreadable_registry_proposes_nothing_and_says_so(self) -> None:
        failures = (
            urllib.error.HTTPError("url", 429, "Too Many Requests", Message(), None),
            http.client.IncompleteRead(b"", 120),
            urllib.error.URLError("unreachable"),
        )
        for failure in failures:
            stderr = io.StringIO()
            with (
                self.subTest(failure=type(failure).__name__),
                unittest.mock.patch.dict(registry._TOKENS, clear=True),
                unittest.mock.patch.object(
                    registry.OPENER, "open", side_effect=failure
                ),
                contextlib.redirect_stderr(stderr),
            ):
                found = followed_tags(
                    "fedora", list(FEDORA), {"follow": "latest"}, "44"
                )
            self.assertEqual(found, [])
            self.assertIn("WARN fedora:44", stderr.getvalue())

    def test_digests_are_read_with_registry_head_requests(self) -> None:
        def _open(request, **_kwargs):
            tag = request.full_url.rsplit("/", 1)[1]
            headers = Message()
            headers["Docker-Content-Digest"] = (
                "sha256:" + hashlib.sha256(FEDORA[tag].encode()).hexdigest()
            )
            return urllib.response.addinfourl(
                io.BytesIO(b""), headers, request.full_url, 200
            )

        with (
            unittest.mock.patch.dict(registry._TOKENS, clear=True),
            unittest.mock.patch.object(
                registry.OPENER, "open", side_effect=_open
            ) as opened,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            found = followed_tags("fedora", list(FEDORA), {"follow": "latest"}, "44")
        self.assertEqual(found, ["45"])
        requests = [call.args[0] for call in opened.call_args_list]
        self.assertTrue(requests)
        for request in requests:
            self.assertEqual(request.get_method(), "HEAD")
            self.assertTrue(
                request.full_url.startswith(
                    "https://registry-1.docker.io/v2/library/fedora/manifests/"  # nocheck: url
                )
            )

    def test_requires_python_keeps_only_supported_minors(self) -> None:
        tags = [
            "3.13-slim",
            "3.14-slim",
            "3.15-slim",
            "3.16-slim",
            "3.15",
            "3.14.2-slim",
        ]
        with (
            unittest.mock.patch(
                "utils.update.follow.requires_python", return_value=">=3.11,<3.16"
            ),
            unittest.mock.patch("utils.update.follow.tag_digest") as digest,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            found = followed_tags(
                "python", tags, {"follow": "requires-python"}, "3.14-slim"
            )
        self.assertEqual(found, ["3.15-slim"])
        digest.assert_not_called()

    def test_requires_python_at_the_cap_proposes_nothing(self) -> None:
        with (
            unittest.mock.patch(
                "utils.update.follow.requires_python", return_value=">=3.11,<3.15"
            ),
            unittest.mock.patch(
                "utils.update.follow.tag_digest", return_value="sha256:one"
            ) as digest,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            found = followed_tags(
                "python",
                ["3.14-slim", "3.15-slim"],
                {"follow": "requires-python"},
                "3.14-slim",
            )
        self.assertEqual(found, [])
        digest.assert_not_called()

    def test_a_tag_without_a_registry_digest_raises(self) -> None:
        with (
            unittest.mock.patch(
                "utils.update.follow.manifest_digest", return_value=None
            ),
            self.assertRaises(RuntimeError),
        ):
            tag_digest("fedora", "latest")


if __name__ == "__main__":
    unittest.main()
