# covers: utils/docker/registry.py
from __future__ import annotations

import concurrent.futures
import io
import os
import tempfile
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
import urllib.response
from email.message import Message
from pathlib import Path

from utils.docker import registry

ARM = "sha256:" + "a" * 64
AMD = "sha256:" + "b" * 64
ATT = "sha256:" + "c" * 64
HEAD = "sha256:" + "d" * 64
SINGLE = "sha256:" + "e" * 64


class _IsolatedProbeCache(unittest.TestCase):
    """Give each test its own probe cache and no mirror."""

    def setUp(self) -> None:
        super().setUp()
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        for patcher in (
            mock.patch.object(registry, "_CACHE_ROOT", Path(cache.name)),
            mock.patch.dict(os.environ, {"INFINITO_GHCR_MIRROR_PREFIX": ""}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)


def _headers(values: dict[str, str] | None = None) -> Message:
    msg = Message()
    for key, value in (values or {}).items():
        msg[key] = value
    return msg


class _Resp:
    def __init__(self, status: int = 200, headers=None, body: bytes = b""):
        self.status = status
        self.headers = _headers(headers)
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False


def _http_error(code: int, headers=None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://reg/v2", code, "err", _headers(headers), io.BytesIO(b"")
    )


class TestManifestExists(_IsolatedProbeCache):
    def test_present_returns_true(self) -> None:
        with mock.patch.object(
            registry.OPENER, "open", return_value=_Resp(status=200)
        ) as opened:
            self.assertIs(registry.manifest_exists("postgres", "16"), True)
        url = opened.call_args.args[0].full_url
        self.assertEqual(
            url, "https://registry-1.docker.io/v2/library/postgres/manifests/16"
        )

    def test_absent_returns_false(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=_http_error(404)):
            self.assertIs(registry.manifest_exists("postgres", "999"), False)

    def test_network_error_is_indeterminate(self) -> None:
        with mock.patch.object(
            registry.OPENER, "open", side_effect=urllib.error.URLError("x")
        ):
            self.assertIsNone(registry.manifest_exists("postgres", "16"))

    def test_auth_wall_without_realm_is_indeterminate(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=_http_error(401)):
            self.assertIsNone(registry.manifest_exists("quay.io/foo/bar", "1"))

    def test_non_dockerhub_registry_host(self) -> None:
        with mock.patch.object(
            registry.OPENER, "open", return_value=_Resp(status=200)
        ) as opened:
            registry.manifest_exists("quay.io/keycloak/keycloak", "26.6.3")
        url = opened.call_args.args[0].full_url
        self.assertEqual(url, "https://quay.io/v2/keycloak/keycloak/manifests/26.6.3")


class TestManifestDigest(unittest.TestCase):
    def test_a_malformed_content_digest_is_indeterminate(self) -> None:
        with mock.patch.object(
            registry.OPENER,
            "open",
            return_value=_Resp(
                status=200, headers={"Docker-Content-Digest": "sha256:/../../x"}
            ),
        ):
            digest = registry.manifest_digest("roundcube/roundcubemail", "1.7.5-apache")
        self.assertIsNone(digest)

    def test_returns_the_content_digest_of_a_head_request(self) -> None:
        with mock.patch.object(
            registry.OPENER,
            "open",
            return_value=_Resp(status=200, headers={"Docker-Content-Digest": HEAD}),
        ) as opened:
            digest = registry.manifest_digest("roundcube/roundcubemail", "1.7.5-apache")
        self.assertEqual(digest, HEAD)
        request = opened.call_args.args[0]
        self.assertEqual(request.get_method(), "HEAD")
        self.assertIn(
            "application/vnd.oci.image.index.v1+json", request.headers["Accept"]
        )
        self.assertEqual(
            request.full_url,
            "https://registry-1.docker.io/v2/roundcube/roundcubemail/manifests/1.7.5-apache",
        )

    def test_missing_tag_has_no_digest(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=_http_error(404)):
            self.assertIsNone(registry.manifest_digest("postgres", "999"))

    def test_rate_limit_has_no_digest(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=_http_error(429)):
            self.assertIsNone(registry.manifest_digest("postgres", "16"))

    def test_answer_without_digest_header_has_no_digest(self) -> None:
        with mock.patch.object(registry.OPENER, "open", return_value=_Resp(status=200)):
            self.assertIsNone(registry.manifest_digest("postgres", "16"))


_HUB_CHALLENGE = (
    'Bearer realm="https://auth.docker.io/token",service="registry.docker.io",'
    'scope="repository:library/postgres:pull"'
)


class TestTokenReuse(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(registry._TOKENS, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.issued: list[str] = []
        self.valid = "fresh"
        self.token_body = b'{"token": "fresh"}'

    def _open(self, req, *_args, **_kwargs):
        if req.full_url.startswith("https://auth.docker.io/token"):
            self.issued.append(req.full_url)
            return _Resp(body=self.token_body)
        if req.get_header("Authorization") != f"Bearer {self.valid}":
            raise _http_error(401, {"WWW-Authenticate": _HUB_CHALLENGE})
        return _Resp(headers={"Docker-Content-Digest": HEAD})

    def test_one_token_serves_every_head_on_a_repository(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=self._open):
            digests = [registry.manifest_digest("postgres", tag) for tag in "abcde"]
        self.assertEqual(digests, [HEAD] * 5)
        self.assertEqual(len(self.issued), 1)

    def test_a_stale_token_is_refreshed_once(self) -> None:
        registry._TOKENS[("registry-1.docker.io", "library/postgres")] = "stale"
        with mock.patch.object(registry.OPENER, "open", side_effect=self._open):
            self.assertEqual(registry.manifest_digest("postgres", "16"), HEAD)
            self.assertEqual(registry.manifest_digest("postgres", "17"), HEAD)
        self.assertEqual(len(self.issued), 1)

    def test_a_rejected_fresh_token_is_not_retried_again(self) -> None:
        self.valid = "never"
        with mock.patch.object(registry.OPENER, "open", side_effect=self._open):
            self.assertIsNone(registry.manifest_digest("postgres", "16"))
        self.assertEqual(len(self.issued), 1)

    def test_an_unreadable_token_answer_leaves_no_digest(self) -> None:
        for body in (b"\xff\xfe", b'["fresh"]', b"not json"):
            with (
                self.subTest(body=body),
                mock.patch.dict(registry._TOKENS, clear=True),
                mock.patch.object(registry.OPENER, "open", side_effect=self._open),
            ):
                self.token_body = body
                self.assertIsNone(registry.manifest_digest("postgres", "16"))

    def test_a_token_no_header_can_carry_is_refused(self) -> None:
        for body in (
            b'{"token": "a\\nb"}',
            b'{"token": "a\\r\\nX-Evil: 1"}',
            b'{"token": 7}',
            '{"token": "€"}'.encode(),
        ):
            with (
                self.subTest(body=body),
                mock.patch.object(
                    registry.OPENER, "open", return_value=_Resp(body=body)
                ),
            ):
                self.assertIsNone(
                    registry._bearer_token(_HUB_CHALLENGE, "library/postgres")
                )

    def test_concurrent_heads_all_resolve(self) -> None:
        with (
            mock.patch.object(registry.OPENER, "open", side_effect=self._open),
            concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool,
        ):
            digests = list(
                pool.map(
                    lambda tag: registry.manifest_digest("postgres", tag),
                    [str(n) for n in range(32)],
                )
            )
        self.assertEqual(digests, [HEAD] * 32)


class TestFetchRegistryTags(unittest.TestCase):
    def test_anonymous_tags(self) -> None:
        with mock.patch.object(
            registry.OPENER,
            "open",
            return_value=_Resp(body=b'{"tags": ["1.0.0", "1.1.0"]}'),
        ):
            self.assertEqual(
                registry.fetch_registry_tags("mcr.microsoft.com/foo/bar"),
                ["1.0.0", "1.1.0"],
            )

    def test_bearer_challenge_then_retry(self) -> None:
        challenge = 'Bearer realm="https://auth.example/token",service="reg",scope="repository:foo/bar:pull"'

        def _fake(req, *_a, **_kw):
            url = req.full_url
            if url.startswith("https://auth.example/token"):
                return _Resp(body=b'{"token": "abc"}')
            if "Authorization" not in req.headers and "Authorization" not in {
                k.title(): v for k, v in req.header_items()
            }:
                raise _http_error(401, {"WWW-Authenticate": challenge})
            return _Resp(body=b'{"tags": ["2.0.0"]}')

        with mock.patch.object(registry.OPENER, "open", side_effect=_fake):
            self.assertEqual(registry.fetch_registry_tags("ghcr.io/foo/bar"), ["2.0.0"])

    def test_a_realm_other_than_https_is_never_opened(self) -> None:
        for realm in ("file:///tmp/token.json", "http://169.254.169.254/token"):
            challenge = {"WWW-Authenticate": f'Bearer realm="{realm}",service="reg"'}
            with (
                self.subTest(realm=realm),
                mock.patch.object(
                    registry.OPENER,
                    "open",
                    side_effect=_http_error(401, challenge),
                ) as opened,
            ):
                self.assertEqual(registry.fetch_registry_tags("ghcr.io/foo/bar"), [])
                self.assertEqual(
                    [call.args[0].full_url for call in opened.call_args_list],
                    ["https://ghcr.io/v2/foo/bar/tags/list?n=1000"],
                )

    def test_pagination_follows_link(self) -> None:
        page1 = _Resp(
            headers={"Link": '</v2/library/foo/tags/list?n=100&last=b>; rel="next"'},
            body=b'{"tags": ["a"]}',
        )
        page2 = _Resp(body=b'{"tags": ["b"]}')
        with mock.patch.object(registry.OPENER, "open", side_effect=[page1, page2]):
            self.assertEqual(registry.fetch_registry_tags("foo"), ["a", "b"])

    def test_network_failure_returns_empty(self) -> None:
        with mock.patch.object(
            registry.OPENER, "open", side_effect=urllib.error.URLError("x")
        ):
            self.assertEqual(registry.fetch_registry_tags("foo"), [])

    def test_an_answer_without_a_list_of_tag_strings_returns_empty(self) -> None:
        for body in (
            b"[]",
            b'"tags"',
            b"7",
            b'{"tags": "v1.0.0"}',
            b'{"tags": {"v1": 1}}',
            b'{"tags": ["v1", 2]}',
        ):
            with (
                self.subTest(body=body),
                mock.patch.object(
                    registry.OPENER, "open", return_value=_Resp(body=body)
                ),
            ):
                self.assertEqual(registry.fetch_registry_tags("foo"), [])

    def _listed(self, *pages, max_pages: int = 10) -> tuple[list[str], int]:
        with mock.patch.object(registry, "_request", side_effect=pages) as requested:
            tags = registry.fetch_registry_tags("foo", max_pages=max_pages)
        return tags, requested.call_count

    def test_a_tags_value_that_is_no_list_voids_the_listing(self) -> None:
        for body in (b'{"tags": 0}', b'{"tags": ""}'):
            with self.subTest(body=body):
                self.assertEqual(
                    self._listed(_linked(body), _final(b'{"tags": ["b"]}')), ([], 1)
                )

    def test_a_null_or_missing_tags_value_is_an_empty_page(self) -> None:
        for body in (b'{"tags": null}', b"{}"):
            with self.subTest(body=body):
                self.assertEqual(
                    self._listed(_linked(b'{"tags": ["a"]}'), _final(body)), (["a"], 2)
                )

    def test_a_listing_broken_after_a_valid_page_returns_empty(self) -> None:
        for broken in (_final(b'{"tags": "b"}'), (429, _headers(), None), None):
            with self.subTest(broken=broken):
                self.assertEqual(
                    self._listed(_linked(b'{"tags": ["a"]}'), broken), ([], 2)
                )

    def test_a_listing_longer_than_max_pages_returns_empty(self) -> None:
        first = _linked(b'{"tags": ["a"]}')
        for last, expected in (
            (_final(b'{"tags": ["b"]}'), (["a", "b"], 2)),
            (_linked(b'{"tags": ["b"]}'), ([], 2)),
        ):
            with self.subTest(last=last):
                self.assertEqual(self._listed(first, last, max_pages=2), expected)

    def test_last_cursor_seeds_query(self) -> None:
        with mock.patch.object(
            registry.OPENER,
            "open",
            return_value=_Resp(body=b'{"tags": ["v1.0.0"]}'),
        ) as opened:
            self.assertEqual(
                registry.fetch_registry_tags("registry.gitlab.com/foo/bar", last="v"),
                ["v1.0.0"],
            )
        url = opened.call_args.args[0].full_url
        self.assertEqual(
            url, "https://registry.gitlab.com/v2/foo/bar/tags/list?n=1000&last=v"
        )

    def _page(self, link: str) -> tuple[list[str], list[str]]:
        pages = [
            (200, _headers({"Link": f'<{link}>; rel="next"'}), b'{"tags": ["a"]}'),
            (200, _headers(), b'{"tags": ["b"]}'),
        ]
        with mock.patch.object(registry, "_request", side_effect=pages) as requested:
            tags = registry.fetch_registry_tags("foo")
        return tags, [call.args[0] for call in requested.call_args_list]

    def test_a_link_next_on_the_registry_pages(self) -> None:
        for link in ("/v2/library/foo/tags/list?last=a", _TAGS_NEXT):
            with self.subTest(link=link):
                self.assertEqual(self._page(link), (["a", "b"], [_TAGS, _TAGS_NEXT]))

    def test_a_link_next_off_the_registry_stops_paging(self) -> None:
        for link in (
            "https://evil.example/v2/library/foo/tags/list?last=a",
            "http://registry-1.docker.io/v2/library/foo/tags/list?last=a",
        ):
            with self.subTest(link=link):
                self.assertEqual(self._page(link), ([], [_TAGS]))


_TAGS = "https://registry-1.docker.io/v2/library/foo/tags/list?n=1000"
_TAGS_NEXT = "https://registry-1.docker.io/v2/library/foo/tags/list?last=a"


def _linked(body: bytes) -> tuple[int, Message, bytes]:
    return 200, _headers({"Link": f'<{_TAGS_NEXT}>; rel="next"'}), body


def _final(body: bytes) -> tuple[int, Message, bytes]:
    return 200, _headers(), body


_BLOB = "https://registry-1.docker.io/v2/library/foo/blobs/sha256%3Aabc"


def _reply(req, status: int, headers=None, body: bytes = b""):
    resp = urllib.response.addinfourl(
        io.BytesIO(body), _headers(headers), req.full_url, status
    )
    resp.msg = "reply"
    return resp


class TestBlobRedirect(unittest.TestCase):
    def _fetch(self, location: str):
        seen: list[tuple[str, str | None]] = []

        def _open(_handler, req):
            auth = req.get_header("Authorization")
            seen.append((req.full_url, auth))
            if req.full_url != _BLOB:
                return _reply(req, 200, body=b'{"os": "linux"}')
            if auth is None:
                return _reply(req, 401)
            return _reply(req, 307, {"Location": location})

        with (
            mock.patch.dict(registry._TOKENS, clear=True),
            mock.patch.object(registry, "_bearer_token", return_value="tok"),
            mock.patch.object(urllib.request.HTTPSHandler, "https_open", _open),
            mock.patch.object(urllib.request.HTTPHandler, "http_open", _open),
        ):
            return registry.fetch_blob("foo", "sha256:abc"), seen

    def test_a_cross_host_redirect_drops_the_token(self) -> None:
        blob, seen = self._fetch("https://cdn.example/blob")
        self.assertEqual(blob, {"os": "linux"})
        self.assertEqual(seen[-1], ("https://cdn.example/blob", None))

    def test_a_same_host_redirect_keeps_the_token(self) -> None:
        target = "https://registry-1.docker.io/v2/library/foo/blobs/sha256%3Adef"
        blob, seen = self._fetch(target)
        self.assertEqual(blob, {"os": "linux"})
        self.assertEqual(seen[-1], (target, "Bearer tok"))

    def test_a_redirect_off_https_is_refused(self) -> None:
        for target in (
            "http://registry-1.docker.io/v2/library/foo/blobs/sha256%3Adef",
            "http://cdn.example/blob",
        ):
            with self.subTest(target=target):
                blob, seen = self._fetch(target)
                self.assertIsNone(blob)
                self.assertEqual([url for url, _auth in seen], [_BLOB, _BLOB])


_SINGLE = {
    "config": {"size": 100},
    "layers": [{"size": 900}, {"size": 1_000}],
}
_INDEX = {
    "manifests": [
        {"digest": ARM, "platform": {"os": "linux", "architecture": "arm64"}},
        {"digest": AMD, "platform": {"os": "linux", "architecture": "amd64"}},
        {
            "digest": ATT,
            "platform": {"os": "unknown", "architecture": "unknown"},
        },
    ]
}


class TestManifestTransferSize(_IsolatedProbeCache):
    def test_single_manifest_sums_config_and_layers(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=_SINGLE):
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)

    def test_index_resolves_the_requested_platform(self) -> None:
        with mock.patch.object(
            registry, "fetch_manifest", side_effect=[_INDEX, _SINGLE]
        ) as fetched:
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)
        self.assertEqual(fetched.call_args_list[1].args, ("img", AMD))

    def test_index_without_the_platform_is_indeterminate(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=_INDEX):
            self.assertIsNone(
                registry.manifest_transfer_size("img", "1", architecture="riscv64")
            )

    def test_missing_config_size_counts_layers_only(self) -> None:
        with mock.patch.object(
            registry, "fetch_manifest", return_value={"layers": [{"size": 7}]}
        ):
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 7)

    def test_layerless_manifest_is_indeterminate(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value={"config": {}}):
            self.assertIsNone(registry.manifest_transfer_size("img", "1"))

    def test_a_measured_size_is_served_from_cache(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=_SINGLE):
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)
        with mock.patch.object(registry, "fetch_manifest") as fetched:
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)
        fetched.assert_not_called()

    def test_an_indeterminate_answer_is_not_cached(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=None):
            self.assertIsNone(registry.manifest_transfer_size("img", "1"))
        with mock.patch.object(registry, "fetch_manifest", return_value=_SINGLE):
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)

    def test_platform_is_part_of_the_cache_key(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=_SINGLE):
            self.assertEqual(registry.manifest_transfer_size("img", "1"), 2_000)
        with mock.patch.object(
            registry, "fetch_manifest", return_value={"layers": [{"size": 9}]}
        ):
            self.assertEqual(
                registry.manifest_transfer_size("img", "1", architecture="arm64"), 9
            )


class TestProbeOrder(_IsolatedProbeCache):
    def test_the_mirror_is_probed_before_the_upstream_registry(self) -> None:
        with mock.patch.dict(os.environ, {"INFINITO_GHCR_MIRROR_PREFIX": "mirror"}):
            order = registry.probe_order("postgres")
        self.assertEqual(len(order), 2)
        self.assertTrue(order[0].startswith("ghcr.io/"))
        self.assertTrue(order[0].endswith("/mirror/docker.io/postgres"))
        self.assertEqual(order[1], "postgres")

    def test_upstream_is_the_only_probe_without_a_mirror(self) -> None:
        self.assertEqual(registry.probe_order("postgres"), ["postgres"])

    def test_upstream_answers_when_the_mirror_lacks_the_image(self) -> None:
        with (
            mock.patch.dict(os.environ, {"INFINITO_GHCR_MIRROR_PREFIX": "mirror"}),
            mock.patch.object(
                registry, "fetch_manifest", side_effect=[None, _SINGLE]
            ) as fetched,
        ):
            self.assertEqual(registry.manifest_transfer_size("postgres", "17"), 2_000)
        self.assertEqual(fetched.call_args_list[1].args[0], "postgres")

    def test_unreachable_manifest_is_indeterminate(self) -> None:
        with mock.patch.object(registry, "fetch_manifest", return_value=None):
            self.assertIsNone(registry.manifest_transfer_size("img", "1"))

    def test_nested_index_is_indeterminate(self) -> None:
        with mock.patch.object(
            registry, "fetch_manifest", side_effect=[_INDEX, _INDEX]
        ):
            self.assertIsNone(registry.manifest_transfer_size("img", "1"))


class TestFetchManifest(unittest.TestCase):
    def test_non_dict_body_is_indeterminate(self) -> None:
        with mock.patch.object(registry.OPENER, "open", return_value=_Resp(body=b"[]")):
            self.assertIsNone(registry.fetch_manifest("img", "1"))

    def test_rate_limited_is_indeterminate(self) -> None:
        with mock.patch.object(registry.OPENER, "open", side_effect=_http_error(429)):
            self.assertIsNone(registry.fetch_manifest("img", "1"))

    def test_present_manifest_is_parsed(self) -> None:
        with mock.patch.object(
            registry.OPENER,
            "open",
            return_value=_Resp(body=b'{"layers": []}'),
        ):
            self.assertEqual(registry.fetch_manifest("img", "1"), {"layers": []})


_PLATFORMS = (
    {"digest": ARM, "platform": {"os": "linux", "architecture": "arm64"}},
    {"digest": AMD, "platform": {"os": "linux", "architecture": "amd64"}},
)


class TestImagePlatformDigest(unittest.TestCase):
    def _digest(self, manifest, head):
        with (
            mock.patch.object(registry, "fetch_manifest", return_value=manifest),
            mock.patch.object(registry, "_request", return_value=head),
        ):
            return registry.image_platform_digest(
                "ghcr.io/o/r", "1", os_name="linux", architecture="amd64"
            )

    def test_a_malformed_platform_entry_falls_through_to_a_valid_one(self) -> None:
        manifests = [
            {
                "digest": "sha256:../x",
                "platform": {"os": "linux", "architecture": "amd64"},
            },
            *_PLATFORMS,
        ]
        self.assertEqual(self._digest({"manifests": manifests}, None), AMD)

    def test_an_index_resolves_to_the_platform_manifest(self) -> None:
        self.assertEqual(self._digest({"manifests": list(_PLATFORMS)}, None), AMD)

    def test_a_single_manifest_answers_with_its_content_digest(self) -> None:
        headers = Message()
        headers["Docker-Content-Digest"] = SINGLE
        self.assertEqual(self._digest({"layers": []}, (200, headers, None)), SINGLE)

    def test_an_unreachable_registry_is_indeterminate(self) -> None:
        self.assertIsNone(self._digest(None, None))

    def test_an_index_without_the_platform_is_indeterminate(self) -> None:
        self.assertIsNone(self._digest({"manifests": list(_PLATFORMS[:1])}, None))


if __name__ == "__main__":
    unittest.main()
