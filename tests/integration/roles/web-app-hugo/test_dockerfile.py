from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

DOCKERFILE = PROJECT_ROOT / "roles/web-app-hugo/files/Dockerfile"
ADAPTER = "content/en/news/_content.gotmpl"
UPSTREAM = '{{ $data := partial "helpers/funcs/get-remote-data.html" $url }}\n'
OFFLINE = '{{ $data := resources.Get "news/releases.json" | transform.Unmarshal }}\n'
CUSTOM = "{{ $data := site.Data.news }}\n"
INFO = "layouts/_partials/helpers/funcs/get-github-info.html"
INFO_UPSTREAM = "{{ with try (resources.GetRemote $url $opts) }}\n"
INFO_OFFLINE = '{{ with try (resources.Get "github/hugo.json") }}\n'
INFO_CUSTOM = "{{ return site.Data.github }}\n"


def _step(variable: str) -> str:
    instructions = read_text(str(DOCKERFILE)).replace("\\\n", "").split("\n")
    return next(
        line.removeprefix("RUN ")
        for line in instructions
        if line.startswith("RUN ") and f"{variable}=" in line
    )


def _built(variable: str, file: str, docs_source: str, text: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as src:
        path = Path(src) / file
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
        result = subprocess.run(
            ["sh", "-c", _step(variable)],
            cwd=src,
            env={"HUGO_DOCS_SOURCE": docs_source, "PATH": "/usr/bin:/bin"},
            capture_output=True,
            check=False,
        )
        rewritten = path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return result.returncode, rewritten


class TestTheNewsAdapterRewrite(unittest.TestCase):
    def test_the_hugo_docs_adapter_reads_the_staged_list(self):
        self.assertEqual(_built("adapter", ADAPTER, "true", UPSTREAM), (0, OFFLINE))

    def test_the_hugo_docs_adapter_without_the_upstream_partial_fails(self):
        self.assertNotEqual(_built("adapter", ADAPTER, "true", CUSTOM)[0], 0)

    def test_another_source_keeps_its_adapter(self):
        for adapter in (UPSTREAM, CUSTOM):
            with self.subTest(adapter=adapter):
                self.assertEqual(
                    _built("adapter", ADAPTER, "false", adapter), (0, adapter)
                )


class TestTheGitHubInfoRewrite(unittest.TestCase):
    def test_the_hugo_docs_info_reads_the_staged_file(self):
        self.assertEqual(_built("info", INFO, "true", INFO_UPSTREAM), (0, INFO_OFFLINE))

    def test_the_hugo_docs_info_without_the_remote_fetch_fails(self):
        self.assertNotEqual(_built("info", INFO, "true", INFO_CUSTOM)[0], 0)

    def test_the_hugo_docs_source_without_the_info_partial_fails(self):
        with tempfile.TemporaryDirectory() as src:
            result = subprocess.run(
                ["sh", "-c", _step("info")],
                cwd=src,
                env={"HUGO_DOCS_SOURCE": "true", "PATH": "/usr/bin:/bin"},
                capture_output=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)

    def test_another_source_keeps_its_info(self):
        for info in (INFO_UPSTREAM, INFO_CUSTOM):
            with self.subTest(info=info):
                self.assertEqual(_built("info", INFO, "false", info), (0, info))


if __name__ == "__main__":
    unittest.main()
