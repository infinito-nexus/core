from __future__ import annotations

import importlib.util
import unittest
import unittest.mock
import urllib.error

from . import PROJECT_ROOT

_SOURCE = (
    PROJECT_ROOT / "roles" / "web-app-docs" / "tests" / "e2e" / "cli" / "extract.py"
)
_spec = importlib.util.spec_from_file_location("docs_test_extract", _SOURCE)
extract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(extract)

PAGE = """\
<section id="quick-setup"><h2>Quick Setup</h2>
<section id="development"><h3>Development</h3>
<div class="highlight-bash"><div class="highlight"><pre><span></span>\
<span class="nb">make</span> onboard
</pre></div></div>
</section>
<section id="production"><h3>Production</h3>
<div class="highlight-bash"><div class="highlight"><pre><span></span>\
<span class="nv">APP</span><span class="o">=</span>web-app-x
<span class="nb">echo</span> <span class="s2">&quot;a &amp; b&quot;</span>
</pre></div></div>
</section></section>
"""

WITHOUT = '<section id="overview"><h2>Overview</h2><p>No setup here.</p></section>'


class TestBlock(unittest.TestCase):
    def _parsed(self, page: str) -> str:
        parser = extract.Block()
        parser.feed(page)
        return parser.text

    def test_it_takes_the_block_below_the_production_heading(self) -> None:
        text = self._parsed(PAGE)

        self.assertIn("APP=web-app-x", text)
        self.assertNotIn("make onboard", text)

    def test_entities_come_back_as_characters(self) -> None:
        self.assertIn('"a & b"', self._parsed(PAGE))

    def test_highlight_markup_does_not_reach_the_commands(self) -> None:
        self.assertNotIn("<span", self._parsed(PAGE))

    def test_a_page_without_the_heading_yields_nothing(self) -> None:
        self.assertEqual(self._parsed(WITHOUT).strip(), "")


class TestPageUrl(unittest.TestCase):
    def test_it_addresses_the_deployed_working_tree(self) -> None:
        """`latest` is the newest commit, which need not carry this role.

        A role renamed or added since that commit has no page there, and the
        test then reports a missing production block for a page the version
        never had. The deployed working tree is the one the run just built.
        """
        self.assertEqual(
            extract.page_url("http://host:8036/", "web-app-x"),
            "http://host:8036/deployed/roles/web-app-x/README.html",
        )


class TestFetch(unittest.TestCase):
    def _response(self, status: int, body: bytes = b"<html></html>"):
        response = unittest.mock.MagicMock()
        response.status = status
        response.read.return_value = body
        response.__enter__.return_value = response
        return response

    def test_a_ready_page_is_returned_at_once(self) -> None:
        with unittest.mock.patch.object(extract.urllib.request, "urlopen") as opener:
            opener.return_value = self._response(200, b"<p>ok</p>")

            self.assertEqual(extract.fetch("http://x/", timeout=1), "<p>ok</p>")

    def test_it_waits_while_the_version_is_building(self) -> None:
        answers = [self._response(202), self._response(200, b"<p>ok</p>")]
        with (
            unittest.mock.patch.object(
                extract.urllib.request, "urlopen", side_effect=answers
            ),
            unittest.mock.patch.object(extract.time, "sleep"),
        ):
            self.assertEqual(
                extract.fetch("http://x/", timeout=60, poll=0), "<p>ok</p>"
            )

    def test_a_build_that_never_finishes_times_out(self) -> None:
        with (
            unittest.mock.patch.object(extract.urllib.request, "urlopen") as opener,
            unittest.mock.patch.object(extract.time, "sleep"),
        ):
            opener.return_value = self._response(202)
            with self.assertRaises(TimeoutError):
                extract.fetch("http://x/", timeout=0, poll=0)

    def test_an_error_other_than_building_is_raised(self) -> None:
        failure = urllib.error.HTTPError("http://x/", 404, "gone", {}, None)
        with (
            unittest.mock.patch.object(
                extract.urllib.request, "urlopen", side_effect=failure
            ),
            self.assertRaises(urllib.error.HTTPError),
        ):
            extract.fetch("http://x/", timeout=1)


class TestMainTrust(unittest.TestCase):
    def _run(self, *extra: str):
        response = unittest.mock.MagicMock()
        response.status = 200
        response.read.return_value = PAGE.encode()
        response.__enter__.return_value = response
        with (
            unittest.mock.patch.object(
                extract.urllib.request, "urlopen", return_value=response
            ) as opener,
            unittest.mock.patch.object(extract.ssl, "create_default_context") as tls,
            unittest.mock.patch("sys.stdout"),
        ):
            extract.main(["https://docs.example", "web-app-x", *extra])
        return opener.call_args.kwargs["context"], tls

    def test_a_cafile_verifies_the_vhost_against_it(self) -> None:
        context, tls = self._run("--cafile", "/ca/root.crt")

        tls.assert_called_once_with(cafile="/ca/root.crt")
        self.assertIs(context, tls.return_value)

    def test_an_empty_cafile_keeps_the_default_trust(self) -> None:
        context, tls = self._run("--cafile", "")

        tls.assert_not_called()
        self.assertIsNone(context)


class TestBlockEntry(unittest.TestCase):
    def test_a_page_without_instructions_is_an_error(self) -> None:
        with (
            unittest.mock.patch.object(extract, "fetch", return_value=WITHOUT),
            self.assertRaises(ValueError),
        ):
            extract.block("http://x/", "web-app-x", timeout=1)


if __name__ == "__main__":
    unittest.main()
