from __future__ import annotations

import importlib
import json
import os
import shutil
import socket
import sys
import threading
import unittest
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

library = importlib.import_module("infinito_docs.library")
server = importlib.import_module("infinito_docs.server")

SCRIPT = (
    PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "javascript" / "versions.js"
)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = TemporaryDirectory()
        data = Path(cls._tmp.name)
        cls.library = library.Library("unused", data, 1, data, data / "no-snapshot")
        cls.library.refs = lambda: ("abc123", ["v1.0.0"])
        site = data / "sites" / "latest"
        (site / "html" / "docs").mkdir(parents=True)
        (site / "html" / "index.html").write_text("root", encoding="utf-8")
        (site / "html" / "page.html").write_text("page", encoding="utf-8")
        (site / "html" / "docs" / "index.html").write_text("docs", encoding="utf-8")
        (site / "ref").write_text("abc123", encoding="utf-8")
        (data / "secret.txt").write_text("secret", encoding="utf-8")

        cls._script = patch.object(server, "SCRIPT", SCRIPT)
        cls._script.start()
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(server.DocsHandler, library=cls.library)
        )
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls._script.stop()
        cls._tmp.cleanup()

    def _request(self, path, method="GET"):
        connection = HTTPConnection(
            "127.0.0.1", self.httpd.server_address[1], timeout=5
        )
        connection.request(method, path)
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        connection.close()
        return response.status, response.getheader("Location"), body

    def _bound(self, host):
        httpd = server.DocsServer(
            host, 0, partial(server.DocsHandler, library=self.library)
        )
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        connection = HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", "/latest/")
        self.assertEqual(connection.getresponse().status, 200)
        return httpd.socket

    def test_the_ipv6_wildcard_serves_ipv4_on_the_same_socket(self) -> None:
        bound = self._bound("::")
        self.assertEqual(bound.family, socket.AF_INET6)
        self.assertEqual(bound.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY), 0)

    def test_without_a_host_the_server_stays_on_ipv4(self) -> None:
        self.assertEqual(self._bound("").family, socket.AF_INET)

    def test_root_redirects_to_the_latest_commit(self) -> None:
        self.assertEqual(self._request("/")[:2], (302, "/latest/"))

    def test_version_without_slash_gains_one(self) -> None:
        self.assertEqual(self._request("/latest")[:2], (302, "/latest/"))

    def test_built_files_are_served(self) -> None:
        self.assertEqual(self._request("/latest/"), (200, None, "root"))
        self.assertEqual(self._request("/latest/page.html"), (200, None, "page"))
        self.assertEqual(self._request("/latest/docs/"), (200, None, "docs"))

    def test_directory_without_slash_gains_one(self) -> None:
        self.assertEqual(self._request("/latest/docs")[:2], (302, "/latest/docs/"))

    def test_page_missing_in_a_version_falls_back_to_its_start_page(self) -> None:
        self.assertEqual(self._request("/latest/gone.html")[:2], (302, "/latest/"))

    def test_paths_cannot_leave_the_site(self) -> None:
        self.assertTrue(
            (self.library.sites / "latest" / "html" / "../../../secret.txt")
            .resolve()
            .is_file()
        )
        for path in (
            "/latest/../../../secret.txt",
            "/latest/%2e%2e/%2e%2e/%2e%2e/secret.txt",
        ):
            status, location, body = self._request(path)
            self.assertEqual((status, location), (302, "/latest/"), path)
            self.assertNotIn("secret", body)

    def test_line_breaks_in_a_redirect_stay_inside_its_location(self) -> None:
        site = self.library.translations / "latest" / "de"
        index = self.library.translations / "latest" / "languages.json"
        (site / "html" / "docs").mkdir(parents=True)
        (site / "html" / "index.html").write_text("Hallo", encoding="utf-8")
        (site / "html" / "docs" / "index.html").write_text("Doku", encoding="utf-8")
        index.write_text(
            json.dumps({"known": {"de": "Deutsch"}, "translated": ["de"]}),
            encoding="utf-8",
        )
        try:
            for prefix, body in (("/latest", "docs"), ("/latest/de", "Doku")):
                with self.subTest(prefix=prefix):
                    status, location, _ = self._request(
                        f"{prefix}/x%0d%0aSet-Cookie:injected=1/%2e%2e/docs"
                    )
                    self.assertEqual(
                        (status, location),
                        (302, f"{prefix}/x%0D%0ASet-Cookie:injected=1/../docs/"),
                    )
                    self.assertEqual(self._request(location), (200, None, body))
        finally:
            shutil.rmtree(site)
            index.unlink(missing_ok=True)

    def test_unknown_version_is_not_found(self) -> None:
        self.assertEqual(self._request("/v9.9.9/")[0], 404)

    def test_a_translated_language_starts_its_build_and_an_untranslated_one_is_not_found(
        self,
    ) -> None:
        index = self.library.translations / "latest" / "languages.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(
            json.dumps(
                {"known": {"de": "Deutsch", "aa": "Afar"}, "translated": ["de"]}
            ),
            encoding="utf-8",
        )
        try:
            status, _, body = self._request("/latest/de/")
            self.assertEqual(status, 202)
            self.assertIn("latest/de", body)
            self.assertTrue((self.library.queue / "latest:de").exists())
            self.assertEqual(self._request("/latest/aa/")[0], 404)
            self.assertFalse((self.library.queue / "latest:aa").exists())
        finally:
            (self.library.queue / "latest:de").unlink(missing_ok=True)
            index.unlink(missing_ok=True)

    def test_unbuilt_version_starts_its_build_and_shows_progress(self) -> None:
        status, _, body = self._request("/v1.0.0/page.html")

        self.assertEqual(status, 202)
        self.assertIn('data-build="v1.0.0"', body)
        self.assertIn("<progress", body)
        self.assertTrue((self.library.queue / "v1.0.0").exists())

    def test_opening_a_tag_or_its_translation_stamps_the_tag_and_only_it(self) -> None:
        mark = self.library.opened / "v1.0.0"

        self._request("/v1.0.0/")
        self.assertTrue(mark.is_file(), "an opened tag must leave its stamp")
        os.utime(mark, (1000, 1000))
        self._request("/v1.0.0/de/")
        self._request("/latest/")
        self._request("/v9.9.9/")

        self.assertGreater(
            mark.stat().st_mtime, 1000, "a translation must restamp its tag"
        )
        self.assertEqual(
            [stamp.name for stamp in self.library.opened.iterdir()], ["v1.0.0"]
        )

    def test_api_reports_every_version(self) -> None:
        status, _, body = self._request("/api/versions")

        self.assertEqual(status, 200)
        self.assertEqual(
            [(entry["name"], entry["built"]) for entry in json.loads(body)],
            [("latest", True), ("v1.0.0", False)],
        )

    def test_overview_and_its_script_are_served(self) -> None:
        status, _, body = self._request("/versions/")
        self.assertEqual(status, 200)
        self.assertIn("<tbody data-versions>", body)
        self.assertIn('src="/_docs/versions.js"', body)
        self.assertIn("docsVersions", self._request("/_docs/versions.js")[2])

    def test_head_sends_no_body(self) -> None:
        self.assertEqual(self._request("/latest/", "HEAD"), (200, None, ""))

    def test_a_site_another_replica_just_published_is_served(self) -> None:
        site = self.library.translations / "latest" / "de"
        index = self.library.translations / "latest" / "languages.json"
        (site / "html").mkdir(parents=True)
        (site / "html" / "index.html").write_text("Hallo", encoding="utf-8")
        index.write_text(
            json.dumps({"known": {"de": "Deutsch"}, "translated": ["de"]}),
            encoding="utf-8",
        )
        try:
            with (
                patch.object(library.Library, "servable", return_value=False),
                patch.object(
                    library.Library, "translation_servable", return_value=False
                ),
            ):
                self.assertEqual(self._request("/latest/"), (200, None, "root"))
                self.assertEqual(self._request("/latest/de/"), (200, None, "Hallo"))
            self.assertFalse((self.library.queue / "latest").exists())
            self.assertFalse((self.library.queue / "latest:de").exists())
        finally:
            shutil.rmtree(site)
            index.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
