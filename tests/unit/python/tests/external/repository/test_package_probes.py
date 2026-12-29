# covers: meta/distros.yml
from __future__ import annotations

import gzip
import http.client
import io
import lzma
import tarfile
import unittest
import unittest.mock
import urllib.parse
from collections.abc import Callable

from tests.external.repository import _package_probes as probes
from utils.env.parser import env_setting
from utils.packages.schema import SOURCE_REPO

MIRRORS = env_setting(probes.UBUNTU_MIRRORS_KEY).split()

Answer = Callable[[str], tuple[int, bytes] | BaseException | None]


def _host(url: str) -> str | None:
    return urllib.parse.urlsplit(url).hostname


FIRST, SECOND = (_host(mirror) for mirror in MIRRORS[:2])


def _index(*names: str) -> tuple[int, bytes]:
    return 200, lzma.compress("".join(f"Package: {n}\n\n" for n in names).encode())


def _probe(distro: str, name: str, answer: Answer) -> tuple[probes.Outcome, list[str]]:
    requested: list[str] = []

    def fetch(url: str) -> tuple[int, bytes]:
        requested.append(url)
        reply = answer(url)
        if reply is None:
            raise TimeoutError("timed out")
        if isinstance(reply, BaseException):
            raise reply
        return reply

    with (
        unittest.mock.patch.dict(probes._APT_INDEX_CACHE, clear=True),
        unittest.mock.patch.object(probes, "_get", fetch),
    ):
        outcome = probes._probe(probes.Probe("pkg", distro, name, None, SOURCE_REPO))
    return outcome, requested


class TestUbuntuIndexMirrorFallback(unittest.TestCase):
    def test_a_timed_out_first_mirror_falls_back_to_the_second(self) -> None:
        outcome, requested = _probe(
            "ubuntu", "0ad", lambda url: _index("0ad") if _host(url) == SECOND else None
        )

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(SECOND, outcome.detail)
        self.assertEqual(_host(requested[0]), FIRST)
        self.assertEqual({_host(url) for url in requested}, {FIRST, SECOND})

    def test_every_mirror_failing_leaves_availability_unknown(self) -> None:
        outcome, _ = _probe("ubuntu", "0ad", lambda url: None)

        self.assertIsNone(outcome.available)
        self.assertFalse(outcome.declared)
        self.assertEqual(
            [part.split(":")[0] for part in outcome.detail.split("; ")],
            [_host(mirror) for mirror in MIRRORS],
        )

    def test_a_broken_http_response_falls_back_to_the_next_mirror(self) -> None:
        def answer(url: str) -> tuple[int, bytes] | BaseException:
            if _host(url) == FIRST:
                return http.client.IncompleteRead(b"")
            return _index("0ad")

        outcome, _ = _probe("ubuntu", "0ad", answer)

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(SECOND, outcome.detail)

    def test_a_pocket_one_mirror_lacks_moves_the_whole_index_on(self) -> None:
        def answer(url: str) -> tuple[int, bytes]:
            if _host(url) != FIRST:
                return _index("0ad")
            return (404, b"") if "-updates/" in url else _index("first-only")

        outcome, requested = _probe("ubuntu", "first-only", answer)

        self.assertIs(outcome.available, False, outcome.detail)
        self.assertIn(SECOND, outcome.detail)
        index = probes.APT_INDEX["ubuntu"]
        self.assertEqual(
            sum(_host(url) == SECOND for url in requested),
            len(index.suites) * len(index.components),
        )

    def test_a_name_the_serving_mirror_lacks_is_absent(self) -> None:
        outcome, requested = _probe(
            "ubuntu",
            "missing",
            lambda url: _index("0ad") if _host(url) == FIRST else None,
        )

        self.assertIs(outcome.available, False, outcome.detail)
        self.assertIn(FIRST, outcome.detail)
        self.assertEqual({_host(url) for url in requested}, {FIRST})


ARCH_FIRST, ARCH_SECOND = (_host(mirror) for mirror in probes.ARCH_MIRRORS[:2])


def _arch_db(*names: str) -> tuple[int, bytes]:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name in names:
            desc = f"%NAME%\n{name}\n\n%PROVIDES%\n{name}-virtual=1\n".encode()
            member = tarfile.TarInfo(f"{name}-1-1/desc")
            member.size = len(desc)
            archive.addfile(member, io.BytesIO(desc))
    return 200, buffer.getvalue()


def _probe_arch(name: str, answer: Answer) -> tuple[probes.Outcome, list[str]]:
    with unittest.mock.patch.object(probes, "_ARCH_INDEX_CACHE", []):
        return _probe("arch", name, answer)


class TestArchIndexMirrorFallback(unittest.TestCase):
    def test_a_404_on_the_first_mirror_falls_back_to_the_second(self) -> None:
        outcome, requested = _probe_arch(
            "git",
            lambda url: _arch_db("git") if _host(url) == ARCH_SECOND else (404, b""),
        )

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_SECOND, outcome.detail)
        self.assertEqual(_host(requested[0]), ARCH_FIRST)

    def test_a_provided_name_counts_as_available(self) -> None:
        outcome, _ = _probe_arch("git-virtual", lambda url: _arch_db("git"))

        self.assertIs(outcome.available, True, outcome.detail)

    def test_an_xz_database_with_padding_is_read_from_the_first_mirror(self) -> None:
        padded = lzma.compress(gzip.decompress(_arch_db("git")[1])) + bytes(4)

        outcome, _ = _probe_arch("git", lambda _url: (200, padded))

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_FIRST, outcome.detail)

    def test_every_mirror_failing_leaves_availability_unknown(self) -> None:
        outcome, _ = _probe_arch("git", lambda url: None)

        self.assertIsNone(outcome.available)
        self.assertEqual(
            [part.split(":")[0] for part in outcome.detail.split("; ")],
            [_host(mirror) for mirror in probes.ARCH_MIRRORS],
        )

    def test_a_corrupt_database_moves_the_whole_index_on(self) -> None:
        def answer(url: str) -> tuple[int, bytes]:
            if _host(url) == ARCH_FIRST:
                return 200, b"not a tar"
            return _arch_db("git")

        outcome, _ = _probe_arch("git", answer)

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_SECOND, outcome.detail)

    def test_a_truncated_database_moves_the_whole_index_on(self) -> None:
        status, whole = _arch_db("git")

        def answer(url: str) -> tuple[int, bytes]:
            if _host(url) == ARCH_FIRST:
                return status, whole[: len(whole) // 2]
            return status, whole

        outcome, _ = _probe_arch("git", answer)

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_SECOND, outcome.detail)

    def test_a_gzip_stream_without_its_trailer_moves_the_whole_index_on(
        self,
    ) -> None:
        status, whole = _arch_db("git")

        def answer(url: str) -> tuple[int, bytes]:
            if _host(url) == ARCH_FIRST:
                return status, whole[:-8]
            return status, whole

        outcome, _ = _probe_arch("git", answer)

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_SECOND, outcome.detail)

    def test_a_tar_cut_at_a_member_boundary_moves_the_whole_index_on(self) -> None:
        raw = gzip.decompress(_arch_db("bash", "git")[1])
        cut = gzip.compress(raw[:1024])

        def answer(url: str) -> tuple[int, bytes]:
            if _host(url) == ARCH_FIRST:
                return 200, cut
            return _arch_db("bash", "git")

        outcome, _ = _probe_arch("git", answer)

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertIn(ARCH_SECOND, outcome.detail)


class TestVendorSource(unittest.TestCase):
    def test_a_package_of_a_vendor_source_is_not_sought_in_the_distribution(
        self,
    ) -> None:
        repo = {"baseurl": "https://packages.example.org/stable"}
        for distro in ("debian", "ubuntu", "fedora", "centos"):
            with (
                self.subTest(distro=distro),
                unittest.mock.patch.object(
                    probes, "_get", side_effect=AssertionError("asked")
                ),
            ):
                outcome = probes._probe(
                    probes.Probe("pkg", distro, "example-agent", repo, SOURCE_REPO)
                )
                self.assertTrue(outcome.declared)
                self.assertIsNone(outcome.available)
                self.assertIn(repo["baseurl"], outcome.detail)


class TestDebianIndex(unittest.TestCase):
    def test_debian_reads_deb_debian_org(self) -> None:
        outcome, requested = _probe("debian", "0ad", lambda url: _index("0ad"))

        self.assertIs(outcome.available, True, outcome.detail)
        self.assertEqual({_host(url) for url in requested}, {"deb.debian.org"})
        self.assertTrue(all("/debian/dists/stable" in url for url in requested))


if __name__ == "__main__":
    unittest.main()
