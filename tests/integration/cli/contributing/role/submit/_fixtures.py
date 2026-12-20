from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from cli.contributing.role.audit.findings import CoreTree
from cli.contributing.role.repository.render import (
    CALLER,
    ROLES_DIR,
    repository_name,
)
from cli.contributing.role.submit.entry import Verified, build_entry, read_release
from cli.contributing.role.submit.run import CORE_VERIFY
from cli.contributing.role.verify.hashes import sha256
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    COMMIT,
    RepositoryCase,
    manifest,
)
from utils.roles.custom import MANIFEST_FILE

if TYPE_CHECKING:
    from pathlib import Path

TAG = "v1.0.0"
OWNER = "infinito-nexus"
JOB_LIST = b'[{"apps":"web-app-notesexample","mode":"compose"}]'
AT = "2026-12-16"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout


def green_run(slug: str, commit: str, core_commit: str, url: str) -> dict:
    return {
        "path": str(CALLER),
        "repository": {"full_name": slug},
        "head_repository": {"full_name": slug},
        "head_sha": commit,
        "status": "completed",
        "conclusion": "success",
        "html_url": url,
        "referenced_workflows": [
            {"path": f"{CORE_VERIFY}@{core_commit}", "sha": core_commit}
        ],
    }


class TaggedCase(RepositoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.role = self.parsed.role
        self.target = self.target.parent / repository_name(self.role)
        self.root = self.render(self.parsed)
        git(self.root, "init", "-q", "-b", "main")
        self.commit_all(TAG)
        git(self.root, "tag", TAG)
        self.commit = git(self.root, "rev-parse", "HEAD").strip()
        self.slug = f"{OWNER}/{self.root.name}"
        self.url = f"https://github.com/{self.slug}.git"
        self.run_url = f"https://github.com/{self.slug}/actions/runs/7"
        core = self.target.parent / "core"
        (core / ROLES_DIR).mkdir(parents=True)
        self.tree = CoreTree(core / ROLES_DIR, core / MANIFEST_FILE, core)

    def commit_all(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def entry(self) -> dict:
        release, errors = read_release(self.root, self.url, TAG)
        if release is None:
            raise AssertionError(errors)
        verified = Verified(self.run_url, AT, sha256(JOB_LIST))
        return build_entry(release, OWNER, verified, False)

    def green(self) -> dict:
        return green_run(self.slug, self.commit, COMMIT, self.run_url)
