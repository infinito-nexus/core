# covers: ** reason: it opens SQLite, whose file reads observe cannot record
from __future__ import annotations

import contextlib
import dataclasses
import io
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main, mock

from . import test_script as fixtures

IMAGE_SOURCE = "type=image,source=sha256:"
SYFT = "syft:1"
SYFT_ID = "sha256:syft-1"


def _image_of(call):
    for arg in call:
        if arg.startswith(IMAGE_SOURCE):
            return arg.removeprefix(IMAGE_SOURCE).split(",", 1)[0]
    return None


def _built(runner):
    return sorted(
        image
        for call in runner.calls
        if SYFT in call
        for image in [_image_of(call)]
        if image
    )


def _scanned(runner):
    return sorted(
        Path(arg.removeprefix("sbom:")).name.split(".", 1)[0]
        for call in runner.calls
        if "grype:1" in call
        for arg in call
        if arg.startswith("sbom:")
    )


def _files(directory):
    return sorted(
        path.name
        for path in directory.iterdir()
        if path.name != fixtures.SCRIPT.CACHE_LOCK
    )


class TestSbomCacheAcrossNodes(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.shared = self.root / "sbom"
        self.shared.mkdir()
        self.images = {engine: f"{engine}:1" for engine in fixtures.SCRIPT.ENGINES}

    def tearDown(self):
        self.tmp.cleanup()

    def _layout(self, node, *, image_mount=True):
        work = self.root / node / "work"
        work.mkdir(parents=True, exist_ok=True)
        return fixtures.SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=self.root / "db",
            sbom=self.shared,
            work=work,
            excludes=(),
            exclude_names=(),
            image_mount=image_mount,
        )

    def _targets(self, node, images):
        return fixtures.SCRIPT.container_targets(
            [
                fixtures._container(f"{node}-{image}", image=f"sha256:{image}")
                for image in images
            ]
        )

    def _engines(self, layout, syft_id=SYFT_ID):
        return fixtures.FakeEngines(
            layout, {}, image_ids={SYFT: fixtures._engine_layers(syft_id)}
        )

    def _scan(self, node, images, *, targets=None, runner=None, **layout):
        layout = self._layout(node, **layout)
        runner = runner or self._engines(layout)
        with contextlib.redirect_stdout(io.StringIO()):
            _findings, errors = fixtures.SCRIPT.scan(
                targets or self._targets(node, images),
                fixtures._config(engines=["syft", "grype"]),
                fixtures.SCRIPT.Engines(self.images, runner),
                layout,
                "",
            )
        return runner, errors

    def _cached(self, node, image):
        layout = self._layout(node)
        tag = fixtures.SCRIPT.sbom_fingerprint(
            layout, fixtures.SCRIPT.layer_key([SYFT_ID])
        )
        return fixtures.SCRIPT.sbom_paths(
            dataclasses.replace(layout, sbom_tag=tag), self._targets(node, [image])[0]
        )

    def test_a_node_waiting_for_its_turn_reuses_the_sbom_another_node_built(self):
        second = SimpleNamespace(ident=None, runner=None, errors=None)
        pending = threading.Event()
        readable = fixtures.SCRIPT._readable_json

        def spy(path):
            if threading.get_ident() == second.ident:
                pending.set()
            return readable(path)

        def run_second():
            second.ident = threading.get_ident()
            second.runner, second.errors = self._scan("wrk-02", ["a"])

        node = threading.Thread(target=run_second)
        first = self._engines(self._layout("wrk-01"))

        def engines(argv):
            if _image_of(argv) and node.ident is None:
                node.start()
                self.assertTrue(pending.wait(timeout=30))
            return first(argv)

        with mock.patch.object(fixtures.SCRIPT, "_readable_json", side_effect=spy):
            _runner, errors = self._scan("wrk-01", ["a"], runner=engines)
            node.join(timeout=60)
        self.assertEqual((errors, second.errors), ([], []))
        self.assertEqual((_built(first), _built(second.runner)), (["a"], []))
        self.assertEqual(_scanned(second.runner), ["a"])

    def test_a_different_image_still_gets_its_own_sbom_and_scan(self):
        first, first_errors = self._scan("wrk-01", ["a"])
        second, second_errors = self._scan("wrk-02", ["a", "b"])
        self.assertEqual(first_errors + second_errors, [])
        self.assertEqual((_built(first), _built(second)), (["a"], ["b"]))
        self.assertEqual(_scanned(second), ["a", "b"])

    def test_another_syft_build_never_reuses_an_sbom_of_the_first(self):
        self._scan("wrk-01", ["a"])
        bumped = self._engines(self._layout("wrk-02"), syft_id="sha256:syft-2")
        bumped, bumped_errors = self._scan("wrk-02", ["a"], runner=bumped)
        exported, exported_errors = self._scan("wrk-03", ["a"], image_mount=False)
        self.assertEqual(bumped_errors + exported_errors, [])
        self.assertEqual(_built(bumped), ["a"])
        self.assertTrue(
            any("docker:sha256:a" in call for call in exported.calls if SYFT in call)
        )

    def test_an_unresolved_syft_shares_no_sbom(self):
        runner, errors = self._scan(
            "wrk-01", ["a"], runner=self._engines(self._layout("wrk-01"), syft_id="")
        )
        self.assertEqual((errors, _built(runner)), ([], ["a"]))
        self.assertEqual(_files(self.shared), [])

    def test_a_prune_keeps_the_fresh_sbom_of_another_node(self):
        self._scan("wrk-02", ["b"])
        self._scan("wrk-01", ["a"])
        theirs = self._cached("wrk-02", "b")
        fixtures.SCRIPT.prune_sboms(self._layout("wrk-01"))
        self.assertTrue(all(path.is_file() for path in theirs))
        fixtures._age(*theirs)
        fixtures.SCRIPT.prune_sboms(self._layout("wrk-01"))
        self.assertEqual(
            _files(self.shared), sorted(path.name for path in self._cached("x", "a"))
        )

    def test_a_reused_sbom_is_marked_used_so_no_prune_takes_it(self):
        self._scan("wrk-02", ["a"])
        paths = self._cached("wrk-01", "a")
        fixtures._age(*paths)
        second, errors = self._scan("wrk-01", ["a"])
        fixtures.SCRIPT.prune_sboms(self._layout("wrk-01"))
        self.assertEqual((errors, _built(second)), ([], []))
        self.assertTrue(all(path.is_file() for path in paths))

    def test_a_prune_waits_while_another_node_checks_an_sbom_for_reuse(self):
        self._scan("wrk-02", ["a"])
        paths = self._cached("wrk-02", "a")
        fixtures._age(*paths)
        inside, resume, pruned = (threading.Event() for _ in range(3))
        readable = fixtures.SCRIPT._readable_json
        reused = []

        def checking(path):
            inside.set()
            resume.wait(timeout=30)
            return readable(path)

        reader = threading.Thread(
            target=lambda: reused.append(fixtures.SCRIPT.reusable(paths))
        )
        prune = threading.Thread(
            target=lambda: (
                fixtures.SCRIPT.prune_sboms(self._layout("wrk-01")),
                pruned.set(),
            )
        )
        with mock.patch.object(fixtures.SCRIPT, "_readable_json", side_effect=checking):
            reader.start()
            self.assertTrue(inside.wait(timeout=30))
            prune.start()
            waited = not pruned.wait(timeout=0.5)
            resume.set()
            reader.join(timeout=30)
        prune.join(timeout=30)
        self.assertEqual((waited, reused), (True, [True]))
        self.assertTrue(all(path.is_file() for path in paths))

    def test_every_node_keeps_its_host_sbom_to_itself(self):
        for node in ("wrk-01", "wrk-02"):
            _runner, errors = self._scan(
                node, [], targets=[fixtures.SCRIPT.host_target(node)]
            )
            self.assertEqual(errors, [])
            self.assertTrue((self.root / node / "work" / "host.syft.json").is_file())
        self.assertEqual(_files(self.shared), [])

    def test_an_sbom_cut_off_by_a_failed_build_never_reaches_the_other_nodes(self):
        layout = self._layout("wrk-01")
        (target,) = self._targets("wrk-01", ["a"])

        def crashed(argv):
            for arg in argv:
                if arg.startswith(("syft-json=", "cyclonedx-json=")):
                    written = Path(arg.split("=", 1)[1]).name
                    (self.shared / written).write_text("{", encoding="utf-8")
            return SimpleNamespace(returncode=2, stdout="", stderr="killed")

        (errors,) = fixtures.SCRIPT.run_lanes(
            [[fixtures.SCRIPT.sbom_step(layout, SYFT, target)]],
            crashed,
            1,
            layout,
        )
        self.assertEqual(len(errors), 1)
        self.assertEqual(_files(self.shared), [])


if __name__ == "__main__":
    main()
