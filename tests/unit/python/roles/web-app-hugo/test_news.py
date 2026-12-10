from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-hugo"
RELEASE = {
    "name": "v0.165.0",
    "html_url": "https://github.com/gohugoio/hugo/releases/tag/v0.165.0",
    "published_at": "2026-11-30T10:00:00Z",
    "draft": False,
    "prerelease": False,
    "body": "notes",
    "assets": [{"name": "hugo.tar.gz", "download_count": 1}],
}


def _staged(releases: list[dict]) -> list[dict]:
    tasks = load_yaml_any(str(ROLE / "tasks/02_news.yml"), default_if_missing=[])
    stage = next(
        task
        for task in tasks
        if task.get("register") is None and "200" in str(task.get("when", ""))
    )
    role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
    templar = Templar(
        loader=DataLoader(),
        variables={
            "hugo_news_releases": {"json": releases},
            "HUGO_NEWS_RELEASE_FIELDS": role_vars["HUGO_NEWS_RELEASE_FIELDS"],
        },
    )
    content = stage["ansible.builtin.copy"]["content"]
    return json.loads(templar.template(trust_as_template(content)))


class TestTheStagedReleaseList(unittest.TestCase):
    def test_only_the_fields_the_news_adapter_reads_are_staged(self):
        fields = ("name", "html_url", "published_at", "draft", "prerelease")
        self.assertEqual(
            _staged([RELEASE]), [{key: RELEASE[key] for key in fields}]
        )

    def test_a_new_download_count_leaves_the_staged_list_unchanged(self):
        counted = {**RELEASE, "assets": [{"name": "hugo.tar.gz", "download_count": 2}]}
        self.assertEqual(_staged([RELEASE]), _staged([counted]))


if __name__ == "__main__":
    unittest.main()
