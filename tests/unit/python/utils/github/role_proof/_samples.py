from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.github.role_proof.browser import HTML_FILE, JUNIT_FILE
from utils.github.role_proof.model import (
    CANONICAL,
    INITIAL,
    PASSED,
    PROOF_FILE,
    SCHEMA,
    BrowserRun,
    CliRun,
    Counts,
    Proof,
    RoleProof,
    Row,
    dumped,
)
from utils.github.role_proof.run import Run
from utils.github.role_proof.verdict import Installation
from utils.github.variant.label import parse_label
from utils.symbol_glossary import to_emoji

FIXTURES = Path(__file__).parent / "fixtures"
REPO = "infinito-nexus/core"
BASE = "main"
RUN = 4711
SHA = "a" * 40

NO_TESTS = Counts(passed=0, failed=0, flaky=0, skipped=0)
BROWSER = BrowserRun(
    network=CANONICAL, variant=0, deploy_pass=INITIAL, retried=False, counts=NO_TESTS
)
CLI = CliRun(round=1, deploy_pass=INITIAL, result=PASSED, skips=())
TAIGA = Row(
    role="web-app-taiga",
    variant="0",
    mode="compose",
    network="clearnet",
    tunnel=False,
    distribution="debian",
    filesystem="ext4",
    architecture="amd64",
)


def browser(**counts):
    return replace(BROWSER, counts=replace(NO_TESTS, **counts))


def cli(result, *skips):
    return replace(CLI, result=result, skips=skips)


def role(name, *runs):
    return RoleProof(
        name,
        tuple(run for run in runs if isinstance(run, BrowserRun)),
        tuple(run for run in runs if isinstance(run, CliRun)),
    )


def row(name, **axes):
    return replace(TAIGA, role=name, **axes)


def title(of):
    glyphs = [of.mode, of.network, "vpn" if of.tunnel else "direct"]
    glyphs += [of.distribution, of.filesystem, of.architecture]
    return "".join(map(to_emoji, glyphs)) + f"{of.role}#{of.variant}"


def proof(of, *roles):
    return Proof(SCHEMA, SHA, title(of), of, roles)


def installation(of, *roles):
    return Installation(
        job_id=1,
        conclusion="success",
        label=parse_label(title(of)),
        role=of.role,
        proof=proof(of, *roles),
    )


def job(name, conclusion):
    return f"🎛️ Orchestrate CI (manual) / 0️⃣ Batch ⭐ / {name}", conclusion


def zipped(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def artifact(of, *roles):
    return of.artifact, zipped({PROOF_FILE: dumped(proof(of, *roles))})


def tasks(file):
    waiting = [*load_yaml_any(str(PROJECT_ROOT / file))]
    while waiting:
        task = waiting.pop(0)
        waiting += task.get("block", [])
        yield task


def cli_task(name):
    (real,) = (
        task["name"].replace("{{ application_id }}", name)
        for task in tasks("roles/test-e2e-cli/tasks/run_one.yml")
        if task.get("register") == "_cli_run"
    )
    return (
        f"TASK [test-e2e-cli : {real}] **************\n"
        "\x1b[1;30mtask path: /opt/src/infinito/roles/test-e2e-cli/tasks/x.yml:9\x1b[0m\n"
        "\x1b[0;34m<localhost> ESTABLISH LOCAL CONNECTION FOR USER: root\x1b[0m\n"
    )


def cli_answer(rc, stdout):
    printed = [
        f"{'fatal' if rc else 'ok'}: [localhost] => ",
        "    changed: false",
        "    cmd: set -ea; export CLI_DEADLINE=$((",
        "        $(date +%s) + 7200 )); bash test.sh",
        f"    rc: {rc}",
        "    stderr: ''",
        "    stdout: |-",
        *(f"        {line}" for line in stdout.splitlines()),
    ]
    return "".join(f"\x1b[0;32m{line}\x1b[0m\n" for line in printed) + "\n"


def cli_log(name, rc, stdout):
    return cli_task(name) + cli_answer(rc, stdout)


def put_report(name, folder):
    """Lay a sample report out the way the browser tests of a role leave it.

    Args:
        name: a report Playwright wrote for a made-up spec, its viewer cut out.
        folder: the folder of one run, not there yet.
    """
    (folder / HTML_FILE).parent.mkdir(parents=True)
    shutil.copy(FIXTURES / f"{name}.xml", folder / JUNIT_FILE)
    shutil.copy(FIXTURES / f"{name}.html", folder / HTML_FILE)


PULL_REQUEST = {
    "number": 7,
    "state": "open",
    "changed_files": 1,
    "head": {"sha": SHA, "repo": {"full_name": REPO}},
    "base": {"ref": BASE},
}


@dataclass(frozen=True)
class FakeGitHub:
    """
    Args:
        jobs: ``(name, conclusion)`` of each job, numbered from 1.
        artifacts: ``(name, zip)`` of each artifact, numbered from 1 in the
            order GitHub lists them, which is the newest first.
        files: the paths the pull request changes.
        roles: the names below ``roles/`` of the tested commit.
        comments: ``(login, body)`` of each comment, numbered from 1.
        found: the pull requests of the commit when the report starts.
        judged: the pull request as it stands after its files were listed.
        writes: the arguments of every call that writes.
        downloads: the number of every artifact that was asked for.
    """

    jobs: list
    artifacts: list
    files: list
    roles: list
    comments: list
    found: list
    judged: dict
    writes: list = field(init=False, default_factory=list)
    downloads: list = field(init=False, default_factory=list)

    @property
    def run(self):
        return Run(gh=self, repo=REPO, base=BASE, number=RUN, commit=SHA)

    def __call__(self, args):
        if "--method" in args:
            self.writes.append(args[2:])
            return b"{}"
        path = next(part for part in args if part.startswith("repos/"))
        if download := re.search(r"/artifacts/(\d+)/zip$", path):
            return self.download(int(download[1]))
        listed = next(
            found for part, found in self.answers().items() if re.search(part, path)
        )
        lines = [json.dumps(entry, ensure_ascii=False) for entry in listed]
        return "\n".join(lines).encode()

    def download(self, number):
        self.downloads.append(number)
        return self.artifacts[number - 1][1]

    def answers(self):
        return {
            r"/jobs\?": [
                {"id": n, "name": name, "conclusion": conclusion}
                for n, (name, conclusion) in enumerate(self.jobs, 1)
            ],
            r"/artifacts\?": [
                {
                    "id": n,
                    "name": name,
                    "expired": False,
                    "size_in_bytes": len(blob or b""),
                    "created_at": f"2026-12-24T{23 - n % 24:02}:00:00Z",
                }
                for n, (name, blob) in enumerate(self.artifacts, 1)
            ],
            r"/commits/\w+/pulls": self.found,
            r"/trees/": [{"path": name} for name in self.roles],
            r"/comments\?": [
                {"id": n, "login": login, "body": body}
                for n, (login, body) in enumerate(self.comments, 1)
            ],
            r"/files\?": [
                {"filename": name, "previous_filename": None} for name in self.files
            ],
            r"/pulls/7$": [self.judged],
        }


EMPTY = FakeGitHub(
    jobs=[],
    artifacts=[],
    files=[],
    roles=[],
    comments=[],
    found=[PULL_REQUEST],
    judged=PULL_REQUEST,
)
