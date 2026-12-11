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


def _adapter_step() -> str:
    instructions = read_text(str(DOCKERFILE)).replace("\\\n", "").split("\n")
    return next(
        line.removeprefix("RUN ")
        for line in instructions
        if line.startswith("RUN ") and "adapter=" in line
    )


def _built(docs_source: str, adapter: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as src:
        path = Path(src) / ADAPTER
        path.parent.mkdir(parents=True)
        path.write_text(adapter, encoding="utf-8")
        result = subprocess.run(
            ["sh", "-c", _adapter_step()],
            cwd=src,
            env={"HUGO_DOCS_SOURCE": docs_source, "PATH": "/usr/bin:/bin"},
            capture_output=True,
            check=False,
        )
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return result.returncode, text


class TestTheNewsAdapterRewrite(unittest.TestCase):
    def test_the_hugo_docs_adapter_reads_the_staged_list(self):
        self.assertEqual(_built("true", UPSTREAM), (0, OFFLINE))

    def test_the_hugo_docs_adapter_without_the_upstream_partial_fails(self):
        self.assertNotEqual(_built("true", CUSTOM)[0], 0)

    def test_another_source_keeps_its_adapter(self):
        for adapter in (UPSTREAM, CUSTOM):
            with self.subTest(adapter=adapter):
                self.assertEqual(_built("false", adapter), (0, adapter))


if __name__ == "__main__":
    unittest.main()
