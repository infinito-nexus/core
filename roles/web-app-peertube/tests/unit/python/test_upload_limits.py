from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FunctionLoader,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles/web-app-peertube"
UPLOAD = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["peertube"]["upload"]
LOCATION = re.compile(
    r"^  location (?:(=|~) )?(\S+) \{\n(.*?)^  \}", re.MULTILINE | re.DOTALL
)
BODY_LIMIT = re.compile(r"client_max_body_size\s+(\S+);")


def rendered_vhost() -> str:
    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"vhost": read_text(str(ROLE / "templates/proxy.conf.j2"))}),
                FunctionLoader(lambda _name: ""),
            ]
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    limits = {f"PEERTUBE_UPLOAD_{key.upper()}": value for key, value in UPLOAD.items()}
    return env.get_template("vhost").render(domain="video.example.test", **limits)


def body_limit(path: str) -> str | None:
    """
    Args:
        path: the request path.

    Returns:
        The body limit of the location nginx picks for the path: an exact match
        first, then the first matching regular expression in file order. ``None``
        when only a prefix location is left.
    """
    locations = LOCATION.findall(rendered_vhost())
    exact = [body for kind, uri, body in locations if kind == "=" and uri == path]
    regex = [
        body for kind, uri, body in locations if kind == "~" and re.search(uri, path)
    ]
    for body in exact + regex:
        limit = BODY_LIMIT.search(body)
        return limit.group(1) if limit else None
    return None


class TestUploadLimits(unittest.TestCase):
    def test_every_resumable_upload_gets_the_resumable_limit(self) -> None:
        for path in (
            "/api/v1/videos/upload-resumable",
            "/api/v1/videos/9c9de5e8-0a1e-484a-b099-e80766180a6d/source/replace-resumable",
            "/api/v1/videos/kkGMgK9ZtnKfYAgnEtQxbv/source/replace-resumable",
            "/api/v1/users/42/imports/import-resumable",
        ):
            with self.subTest(path=path):
                self.assertEqual(body_limit(path), str(UPLOAD["resumable_max_size"]))

    def test_other_api_requests_keep_the_api_limit(self) -> None:
        for path in (
            "/api/v1/videos/42",
            "/api/v1/videos/42/source",
            "/api/v1/videos/42/source/replace-resumable/extra",
            "/api/v1/users/me/avatar/pick",
        ):
            with self.subTest(path=path):
                self.assertEqual(body_limit(path), UPLOAD["api_max_size"])

    def test_a_plain_video_upload_keeps_the_video_limit(self) -> None:
        for path in ("/api/v1/videos/upload", "/api/v1/videos/42/studio/edit"):
            with self.subTest(path=path):
                self.assertEqual(body_limit(path), UPLOAD["video_max_size"])


if __name__ == "__main__":
    unittest.main()
