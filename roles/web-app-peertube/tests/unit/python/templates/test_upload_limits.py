# covers: roles/web-app-peertube/** roles/sys-svc-proxy/templates/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from .._inventory import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    ROLE,
)
from ._vhost import upload

UPLOAD = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["peertube"]["upload"]


class TestUploadLimits(unittest.TestCase):
    def test_every_resumable_upload_gets_the_resumable_limit(self) -> None:
        for path in (
            "/api/v1/videos/upload-resumable",
            "/api/v1/videos/9c9de5e8-0a1e-484a-b099-e80766180a6d/source/replace-resumable",
            "/api/v1/videos/kkGMgK9ZtnKfYAgnEtQxbv/source/replace-resumable",
            "/api/v1/users/42/imports/import-resumable",
        ):
            with self.subTest(path=path):
                self.assertEqual(upload(path).limit, str(UPLOAD["resumable_max_size"]))

    def test_other_api_requests_keep_the_api_limit(self) -> None:
        for path in (
            "/api/v1/videos/42",
            "/api/v1/videos/42/source",
            "/api/v1/videos/42/source/replace-resumable/extra",
            "/api/v1/users/me/avatar/pick",
        ):
            with self.subTest(path=path):
                self.assertEqual(upload(path).limit, UPLOAD["api_max_size"])

    def test_a_plain_video_upload_keeps_the_video_limit(self) -> None:
        for path in ("/api/v1/videos/upload", "/api/v1/videos/42/studio/edit"):
            with self.subTest(path=path):
                self.assertEqual(upload(path).limit, UPLOAD["video_max_size"])


if __name__ == "__main__":
    unittest.main()
