# covers: utils/github/role_proof/run.py utils/github/variant/label.py .github/workflows/call-orchestrator.yml .github/workflows/call-test-deploy.yml
from __future__ import annotations

import io
import json
import re
import struct
import unittest
import zipfile
from dataclasses import replace

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.github.role_proof.model import MAX_TEXT, PASSED, PROOF_FILE, dumped
from utils.github.role_proof.run import MAX_PROOF_BYTES, held_roles, installations

from ._samples import EMPTY, TAIGA, artifact, cli, job, proof, role, row, title, zipped

GITEA = row("web-app-gitea", mode="swarm", network="tor", tunnel=True)
NEW = row("web-app-new")
RAN = role(TAIGA.role, cli(PASSED))
HELD = frozenset({TAIGA.role, GITEA.role, NEW.role})
KNOWN = {TAIGA.role: TAIGA.role, GITEA.role: GITEA.role}.get


def read(jobs, artifacts):
    gh = replace(EMPTY, jobs=jobs, artifacts=artifacts)
    return installations(gh.run, HELD, KNOWN)


def only(of, *artifacts):
    (found,) = read([job(title(of), "success")], list(artifacts))
    return found


def endless(text):
    """A zip whose directory puts the file at the last byte 64 bits can name."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        member = zipfile.ZipInfo(PROOF_FILE)
        member.extra = struct.pack("<HHQ", 1, 8, 2**64 - 1)
        archive.writestr(member, text)
    whole = buffer.getvalue()
    offset = whole.rindex(b"PK\x01\x02") + 42
    return whole[:offset] + b"\xff" * 4 + whole[offset + 4 :]


def job_names(workflow, star):
    """The name every named job of a workflow gets, by job id, in batch 0."""
    path = PROJECT_ROOT / ".github/workflows" / workflow
    for key, real in load_yaml_any(str(path))["jobs"].items():
        if "name" in real:
            name = real["name"].replace("${{ inputs.index }}", "0")
            yield key, real, re.sub(r"\$\{\{.+?\}\}", star, name)


class TestWorkflows(unittest.TestCase):
    def test_the_batches_and_their_planning_job_are_known_by_their_real_names(self):
        for star in ("", " ⭐"):
            batches = [
                name
                for _, real, name in job_names("call-orchestrator.yml", star)
                if real.get("uses", "").endswith("/call-test-deploy.yml")
            ]
            (planning,) = (
                name
                for key, _, name in job_names("call-test-deploy.yml", star)
                if key == "discover"
            )
            jobs = [
                (f"CI / {batch} / {name}", "success")
                for batch in batches
                for name in (planning, title(TAIGA))
            ]
            with self.subTest(star):
                self.assertGreater(len(batches), 1)
                self.assertEqual(
                    [row.role for row in read(jobs, [])], [TAIGA.role] * len(batches)
                )


class TestRows(unittest.TestCase):
    def test_every_deploy_row_finds_its_own_file_and_nothing_else_is_a_row(self):
        found = read(
            [
                ("🎛️ Orchestrate CI (manual) / test / 🧪 Test unit", "failure"),
                ("🎛️ Orchestrate CI (manual) / 🏁 Finish pipeline", "failure"),
                job("🔍 Batch 0 ⭐", "success"),
                job("matrix.label", "skipped"),
                job(title(TAIGA), "success"),
                job(title(GITEA), "failure"),
            ],
            [artifact(GITEA), artifact(TAIGA, RAN), ("playwright-x", b"?")],
        )
        self.assertEqual(
            {(r.job_id, r.role, r.conclusion, r.proof.row) for r in found},
            {(5, TAIGA.role, "success", TAIGA), (6, GITEA.role, "failure", GITEA)},
        )

    def test_a_batch_that_broke_before_its_rows_is_one_that_is_not_green(self):
        for conclusion in ("failure", "timed_out", None):
            with self.subTest(conclusion):
                (found,) = read([job("🔍 Batch 0 ⭐", conclusion)], [])
                self.assertFalse(found.green)

    def test_a_name_no_role_can_have_is_no_role(self):
        def too_long(name):
            raise OSError(name)

        for decode in (str, too_long):
            gh = replace(EMPTY, jobs=[job(title(TAIGA) + "/../..", "success")])
            (found,) = installations(gh.run, HELD, decode)
            self.assertIsNone(found.role)

    def test_a_title_nobody_can_read_still_is_a_row(self):
        titles = ["🐳🌐🛣️🌀🐘🖥️🔺𓏛Tai🐳a#0", "any text", "🔍 Batch zero"]
        found = read([job(name, "failure") for name in titles], [artifact(TAIGA, RAN)])
        self.assertEqual(
            [(r.conclusion, r.label, r.proof) for r in found],
            [("failure", None, None)] * 3,
        )

    def test_a_title_longer_than_a_file_may_repeat_names_no_row(self):
        name = "Taiga " + "x" * MAX_TEXT
        (found,) = read([job(title(TAIGA).replace(TAIGA.role, name), "success")], [])
        self.assertIsNone(found.label)

    def test_a_display_name_may_hold_a_slash(self):
        name = title(TAIGA).replace(TAIGA.role, "Taiga / Board")
        (found,) = read([job(name, "failure")], [])
        self.assertEqual((found.label.name, found.role), ("Taiga / Board", None))

    def test_a_role_new_to_the_default_branch_keeps_its_file_and_gets_no_name(self):
        found = only(NEW, artifact(NEW, role(NEW.role, cli(PASSED))))
        self.assertEqual((found.role, found.proof.row), (None, NEW))

    def test_two_jobs_with_one_title_leave_nobody_a_proof(self):
        found = read([job(title(TAIGA), "success")] * 2, [artifact(TAIGA, RAN)])
        self.assertEqual([entry.proof for entry in found], [None, None])


class TestProofs(unittest.TestCase):
    def test_a_file_that_does_not_fit_its_job_is_no_proof(self):
        good = proof(TAIGA, RAN)
        cases = {
            "another commit": replace(good, commit="b" * 40),
            "the title of another row": replace(good, label=title(GITEA)),
            "another distribution": replace(
                good, row=replace(TAIGA, distribution="fedora")
            ),
            "another role": replace(good, row=replace(TAIGA, role=GITEA.role)),
        }
        for name, forged in cases.items():
            for uploaded_as in {TAIGA.artifact, forged.row.artifact}:
                with self.subTest(name, uploaded_as=uploaded_as):
                    upload = uploaded_as, zipped({PROOF_FILE: dumped(forged)})
                    self.assertIsNone(only(TAIGA, upload).proof)

    def test_two_files_that_fit_an_unknown_title_are_no_proof(self):
        first = proof(NEW)
        second = replace(first, row=replace(NEW, role=GITEA.role))
        uploads = [
            (made.row.artifact, zipped({PROOF_FILE: dumped(made)}))
            for made in (first, second)
        ]
        self.assertIsNotNone(only(NEW, uploads[0]).proof)
        self.assertIsNone(only(NEW, *uploads).proof)

    def test_a_broken_upload_is_no_proof(self):
        text = dumped(proof(TAIGA, RAN))
        whole = zipped({PROOF_FILE: text})
        cases = {
            "no zip": b"hello",
            "a cut zip": whole[: len(whole) // 2],
            "a damaged zip": whole[:40] + b"\0" * 20 + whole[60:],
            "a zip with an endless offset": endless(text),
            "another file name": zipped({f"../{PROOF_FILE}": text}),
            "no text": zipped({PROOF_FILE: b"\xff\xfe\x00"}),
            "a zip bomb": zipped({PROOF_FILE: " " * (MAX_PROOF_BYTES + 1) + text}),
            "a field too many": zipped(
                {PROOF_FILE: json.dumps({**json.loads(text), "extra": 1})}
            ),
        }
        for name, blob in cases.items():
            with self.subTest(name):
                self.assertIsNone(only(TAIGA, (TAIGA.artifact, blob)).proof)

    def test_a_zip_no_upload_writes_is_not_unpacked(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_LZMA) as archive:
            archive.writestr(PROOF_FILE, dumped(proof(TAIGA, RAN)))
        self.assertIsNone(only(TAIGA, (TAIGA.artifact, buffer.getvalue())).proof)

    def test_an_upload_above_the_limit_is_no_proof(self):
        name, blob = artifact(TAIGA, RAN)
        self.assertIsNotNone(only(TAIGA, (name, blob)).proof)
        padded = b"\0" * MAX_PROOF_BYTES + blob
        self.assertIsNone(only(TAIGA, (name, padded)).proof)

    def test_a_rerun_counts_with_its_newest_file_alone(self):
        first, good = (TAIGA.artifact, b"first"), artifact(TAIGA, RAN)
        self.assertEqual(only(TAIGA, good, first).proof.roles, (RAN,))
        huge = TAIGA.artifact, b"\0" * (MAX_PROOF_BYTES + 1)
        for later in ((TAIGA.artifact, b"second"), huge):
            self.assertIsNone(only(TAIGA, later, good).proof)

    def test_only_files_that_can_fit_a_row_are_loaded_and_only_once(self):
        junk = [(f"role-proof-junk-{n}", b"") for n in range(5)]
        titles = [title(TAIGA), title(NEW), title(NEW).replace(NEW.role, "Unknown")]
        gh = replace(
            EMPTY,
            jobs=[job(name, "success") for name in titles],
            artifacts=[*junk, artifact(TAIGA, RAN), artifact(NEW)],
        )
        installations(gh.run, HELD, KNOWN)
        self.assertEqual(sorted(gh.downloads), [6, 7])


class TestHeldRoles(unittest.TestCase):
    def test_the_names_come_from_the_tested_commit(self):
        gh = replace(EMPTY, roles=[TAIGA.role, "a\u0085b\u2028c"])
        self.assertEqual(held_roles(gh.run), {TAIGA.role, "a\u0085b\u2028c"})


if __name__ == "__main__":
    unittest.main()
