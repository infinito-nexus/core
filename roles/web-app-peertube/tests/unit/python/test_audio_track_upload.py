# covers: roles/web-app-peertube/** roles/sys-svc-proxy/templates/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import re
import unittest
from typing import NamedTuple

from jinja2 import ChoiceLoader, DictLoader, FunctionLoader

from utils.cache.files import PROJECT_ROOT, read_text

from ._inventory import APP, ROLE, UPSTREAM, environment, render

TEMPLATE = "proxy.conf.j2"
PROXYING = "roles/sys-svc-proxy/templates/location/html.conf.j2"
UPSTREAM_PASS = "proxy_pass http://peertube.example$request_uri;"
LIMITS = (
    "PEERTUBE_UPLOAD_VIDEO_MAX_SIZE",
    "PEERTUBE_UPLOAD_VIDEO_FILE_MAX_SIZE",
    "PEERTUBE_UPLOAD_RESUMABLE_MAX_SIZE",
    "PEERTUBE_UPLOAD_API_MAX_SIZE",
    "PEERTUBE_UPLOAD_API_FILE_MAX_SIZE",
    "PEERTUBE_TRACKER_READ_TIMEOUT",
)
VIDEO = "/api/v1/videos/9c9de5e8-0a1e-484a-b099-e80766180a6d"
_COMMENT = re.compile(r"(?m)#.*$")
_TOKEN = re.compile(r'"[^"]*"|[^\s;{}"]+|[;{}]')


class Location(NamedTuple):
    modifier: str
    path: str
    directives: dict[str, str]


class Upload(NamedTuple):
    limit: str
    announced_limit: str
    request_buffering: str
    upstream: str


def rendered() -> str:
    """
    Returns:
        The vhost with the real location that proxies, and every other shared
        include left out.
    """
    sources = {
        TEMPLATE: read_text(str(ROLE / "templates" / TEMPLATE)),
        PROXYING: read_text(str(PROJECT_ROOT / PROXYING)),
    }
    env = environment(
        ChoiceLoader([DictLoader(sources), FunctionLoader(lambda _name: "")])
    )
    env.filters["entity_name"] = lambda role: role.rsplit("-", 1)[-1]
    env.globals["lookup"] = lambda name, *_terms, **_options: (
        UPSTREAM_PASS if name == "proxy_pass" else "100m"
    )
    limits = {name: render(f"{{{{ {name} }}}}", UPSTREAM) for name in LIMITS}
    return env.get_template(TEMPLATE).render(
        application_id=APP, domain="video.example", http_port=8011, **limits
    )


def locations() -> list[Location]:
    """
    Returns:
        Every location of the vhost, in the order of the file.
    """
    found: list[Location] = []
    open_blocks: list[Location | None] = []
    statement: list[str] = []
    for token in _TOKEN.findall(_COMMENT.sub("", rendered())):
        if token == "{":
            block = None
            if statement[0] == "location":
                *modifier, path = statement[1:]
                block = Location("".join(modifier), path, {})
                found.append(block)
            elif statement[0] == "limit_except":
                block = open_blocks[-1]
                block.directives["limit_except"] = " ".join(statement[1:])
            open_blocks.append(block)
        elif token == "}":
            open_blocks.pop()
        elif token == ";":
            if open_blocks[-1] is not None:
                name, *values = statement
                if name == "add_header":
                    name, *values = values
                open_blocks[-1].directives[name] = " ".join(values)
        else:
            statement.append(token)
            continue
        statement = []
    return found


def picked(path: str) -> Location:
    """
    Args:
        path: the path of a request.

    Returns:
        The location nginx picks: an exact match first, then the first matching
        expression, then the longest prefix.
    """
    declared = locations()
    exact = [
        entry for entry in declared if entry.modifier == "=" and entry.path == path
    ]
    expressions = [
        entry
        for entry in declared
        if entry.modifier == "~" and re.search(entry.path, path)
    ]
    prefixes = [
        entry
        for entry in declared
        if not entry.modifier and path.startswith(entry.path)
    ]
    longest = sorted(prefixes, key=lambda entry: len(entry.path), reverse=True)
    return [*exact, *expressions, *longest][0]


def upload(path: str) -> Upload:
    """
    Args:
        path: the path of an upload.

    Returns:
        What nginx applies to it. The limit counts in the location it picks,
        while buffering is up to the location that proxies, which may be the
        named one that ``try_files`` hands the request to.
    """
    location = picked(path)
    proxying = location
    if "proxy_pass" not in location.directives:
        target = location.directives["try_files"].split()[-1]
        [proxying] = [entry for entry in locations() if entry.path == target]
    return Upload(
        location.directives["client_max_body_size"],
        location.directives.get("X-File-Maximum-Size", ""),
        proxying.directives["proxy_request_buffering"],
        proxying.directives["proxy_pass"],
    )


class TestAudioTrackUpload(unittest.TestCase):
    TRACKS = (
        f"{VIDEO}/audio-tracks/de",
        f"{VIDEO}/audio-tracks/pt-BR",
        "/api/v1/videos/42/audio-tracks/zh-Hans",
    )

    def test_a_track_may_be_as_large_as_a_video(self) -> None:
        video = upload("/api/v1/videos/upload")
        for path in self.TRACKS:
            with self.subTest(path=path):
                track = upload(path)
                self.assertEqual(track.limit, video.limit)
                self.assertEqual(track.announced_limit, video.announced_limit)

    def test_a_track_is_passed_on_while_it_arrives(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                self.assertEqual(upload(path).request_buffering, "off")

    def test_a_track_takes_only_the_methods_a_fork_serves_there(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                directives = picked(path).directives
                self.assertEqual(
                    directives.get("limit_except", "").split(),
                    ["PUT", "DELETE", "OPTIONS"],
                )
                self.assertEqual(directives["deny"], "all")

    def test_a_track_reaches_the_same_upstream_as_the_api(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                self.assertEqual(
                    upload(path).upstream, upload("/api/v1/videos").upstream
                )


class TestOtherVideoPaths(unittest.TestCase):
    def test_every_other_path_keeps_the_limit_of_the_api(self) -> None:
        api = upload("/api/v1/videos")
        for path in (
            VIDEO,
            f"{VIDEO}/audio-tracks",
            f"{VIDEO}/audio-tracks/de/more",
            f"{VIDEO}/captions/de",
            f"{VIDEO}/thumbnail/audio-tracks",
            "/api/v1/video-playlists/7/audio-tracks/de",
        ):
            with self.subTest(path=path):
                self.assertEqual(upload(path), api)
        self.assertNotEqual(api.limit, upload("/api/v1/videos/upload").limit)

    def test_the_video_uploads_keep_their_locations(self) -> None:
        self.assertEqual(
            upload("/api/v1/videos/upload-resumable").limit,
            str(render("{{ PEERTUBE_UPLOAD_RESUMABLE_MAX_SIZE }}", UPSTREAM)),
        )
        self.assertEqual(
            picked("/api/v1/videos/upload"), picked(f"{VIDEO}/studio/edit")
        )


if __name__ == "__main__":
    unittest.main()
