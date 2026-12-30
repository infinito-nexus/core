from __future__ import annotations

import base64
import hashlib
import json
import tempfile
import unittest
import unittest.mock
import urllib.parse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from . import PROJECT_ROOT

WORKSPACE_FILES = PROJECT_ROOT / "roles/svc-bkp-volume-2-local/tests/e2e/cli/workspace"
WORKSPACE = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
BUCKET = f"ws-{WORKSPACE}-state"
KEY = "order-1/1.tfstate"
VERSIONS = {"v1": b"first state", "v2": b"second state"}
ENV = {
    "BKP_TEST_REPO_ROOT": str(PROJECT_ROOT),
    "BKP_TEST_SEAWEEDFS_URL": "https://s3.example",
    "BKP_TEST_SEAWEEDFS_REGION": "us-east-1",
    "BKP_TEST_SEAWEEDFS_ACCESS_KEY_B64": base64.b64encode(b"access").decode(),
    "BKP_TEST_SEAWEEDFS_SECRET_KEY_B64": base64.b64encode(b"secret").decode(),
}


def load(name: str) -> object:
    """
    Args:
        name: a module of the workspace drill, without ``.py``.

    Returns:
        The loaded module.
    """
    spec = spec_from_file_location(name, str(WORKSPACE_FILES / f"{name}.py"))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


DRILL = load("drill")
CHECK = load("drill_check")


def listing() -> bytes:
    """
    Returns:
        The ``?versions`` listing of ``BUCKET`` with one entry per version.
    """
    entries = "".join(
        f"<Version><Key>{KEY}</Key><VersionId>{version}</VersionId></Version>"
        for version in VERSIONS
    )
    return f"<ListVersionsResult>{entries}</ListVersionsResult>".encode()


def served(objects: dict[str, bytes]):
    """
    Args:
        objects: the body SeaweedFS answers per version id of ``KEY``; a
            version without one answers 404.

    Returns:
        A stand-in for ``drill.request`` that serves the bucket list, the
        version listing and each version's content.
    """

    def request(method, url, headers=None, body=None):
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
        if parts.path == "/":
            return 200, {}, f"<Bucket><Name>{BUCKET}</Name></Bucket>".encode()
        if parts.path == f"/{BUCKET}" and "versions" in query:
            return 200, {}, listing()
        if parts.path == f"/{BUCKET}/{urllib.parse.quote(KEY)}":
            version = query["versionId"][0]
            if version in objects:
                return 200, {}, objects[version]
        return 404, {}, b""

    return request


def versions(objects: dict[str, bytes]) -> dict:
    """
    Args:
        objects: as for ``served``.

    Returns:
        What ``drill.versions`` records for ``WORKSPACE``.
    """
    with (
        unittest.mock.patch.dict("os.environ", ENV),
        unittest.mock.patch.object(DRILL, "request", served(objects)),
    ):
        return DRILL.versions([WORKSPACE])


def drill_state(held: dict) -> dict:
    """
    Args:
        held: the ``versions`` part of the state.

    Returns:
        A full drill state whose other proofs hold.
    """
    return {
        "workspaces": [WORKSPACE],
        "sealed": False,
        "repositories": {WORKSPACE: ["ws-repo"]},
        "organizations": {WORKSPACE: {"organizations": ["ws"], "groups": ["g"]}},
        "versions": held,
    }


def failed(before: dict, after: dict) -> list[str]:
    """
    Args:
        before: the ``versions`` recorded before the backup.
        after: the ``versions`` recorded after the restore.

    Returns:
        The proofs ``drill_check.check`` fails.
    """
    with tempfile.TemporaryDirectory() as scratch:
        paths = []
        for name, held in (("before", before), ("after", after)):
            path = Path(scratch) / f"{name}.json"
            path.write_text(json.dumps(drill_state(held)), encoding="utf-8")
            paths.append(str(path))
        return CHECK.check(*paths)


class TestDrillVersions(unittest.TestCase):
    def test_every_version_is_downloaded_and_held_by_its_digest(self) -> None:
        self.assertEqual(
            versions(VERSIONS),
            {
                WORKSPACE: {
                    BUCKET: {
                        f"{KEY}@{version}": hashlib.sha256(body).hexdigest()
                        for version, body in VERSIONS.items()
                    }
                }
            },
        )

    def test_a_restore_serving_the_same_content_passes(self) -> None:
        self.assertEqual(failed(versions(VERSIONS), versions(VERSIONS)), [])

    def test_negative_control_a_changed_version_content_fails(self) -> None:
        changed = {**VERSIONS, "v2": b"truncated"}
        self.assertEqual(
            failed(versions(VERSIONS), versions(changed)),
            [f"versions of {WORKSPACE} differ after the restore"],
        )

    def test_negative_control_a_version_that_fails_to_download_fails(self) -> None:
        missing = {"v1": VERSIONS["v1"]}
        with self.assertRaisesRegex(DRILL.DrillError, "with 404"):
            versions(missing)


if __name__ == "__main__":
    unittest.main()
