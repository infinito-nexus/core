# covers: roles/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, Any

from ._inventory import (
    APP,
    COMMIT,
    FORK_BUILD,
    FORK_IMAGE,
    REPOSITORY,
    UPSTREAM,
    render,
    tasks,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

GUARD = "tasks/utils/stack/guard.yml"
FORK_PROBLEMS = "PEERTUBE_FORK_PROBLEMS"
SECRET = "hunter2-not-a-real-secret"


def refusal(peertube: Mapping[str, Any], **facts: Any) -> str:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        facts: further variables of the deploy.

    Returns:
        The message the guard stops the deploy with, ``""`` when it passes.
    """
    [guard] = [
        found["ansible.builtin.assert"]
        for found in tasks(GUARD, "ansible.builtin.assert")
        if FORK_PROBLEMS in str(found["ansible.builtin.assert"]["that"])
    ]
    if all(
        render(f"{{{{ {condition} }}}}", peertube, **facts)
        for condition in guard["that"]
    ):
        return ""
    return render(guard["fail_msg"], peertube, **facts)


def refusal_of_checkout(peertube: Mapping[str, Any], checkout: dict[str, str]) -> str:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        checkout: what the inventory sets below ``services.stack.checkout``.

    Returns:
        The message the guard stops the deploy with, ``""`` when it passes.
    """
    services = {"peertube": dict(peertube), "stack": {"checkout": checkout}}
    return refusal(peertube, applications={APP: {"services": services}})


def build(**fork: Any) -> dict[str, Any]:
    """
    Args:
        fork: the keys below ``services.peertube.fork`` to replace.

    Returns:
        The build inventory with those keys replaced.
    """
    return {**FORK_BUILD, "fork": {**FORK_BUILD["fork"], **fork}}


class TestForkGuard(unittest.TestCase):
    def test_every_complete_configuration_passes(self) -> None:
        accepted = {
            "nothing set": {},
            "upstream": UPSTREAM,
            "image": FORK_IMAGE,
            "image without migrations": {**FORK_IMAGE, "fork": {}},
            "build": FORK_BUILD,
            "build without migrations": build(migration_version=""),
            "build of a checkout on the host": build(
                repository="file:///srv/checkouts/peertube"
            ),
        }
        for name, peertube in accepted.items():
            with self.subTest(configuration=name):
                self.assertEqual(refusal(peertube), "")

    def test_a_build_needs_an_address(self) -> None:
        self.assertIn(
            "services.peertube.fork.repository", refusal(build(repository=""))
        )

    def test_a_build_needs_a_full_commit(self) -> None:
        for commit in (
            "",
            "main",
            "v9.0.1",
            COMMIT[:12],
            COMMIT[:39],
            COMMIT + "0",
            COMMIT.upper(),
        ):
            with self.subTest(commit=commit):
                self.assertIn(
                    "services.peertube.fork.commit", refusal(build(commit=commit))
                )

    def test_an_address_or_commit_without_custom_is_refused(self) -> None:
        for key, value in (("repository", REPOSITORY), ("commit", COMMIT)):
            for base in (UPSTREAM, FORK_IMAGE):
                with self.subTest(key=key, base=base):
                    message = refusal({**base, "fork": {key: value}})
                    self.assertIn(f"services.peertube.fork.{key}", message)
                    self.assertIn("services.peertube.custom", message)

    def test_custom_takes_a_boolean_only(self) -> None:
        self.assertIn(
            "services.peertube.custom", refusal({**FORK_BUILD, "custom": "fork"})
        )

    def test_an_address_of_another_form_is_refused(self) -> None:
        for repository in (
            "http://git.example/peertube.git",
            "ssh://git@git.example/peertube.git",
            "git@git.example:fork/peertube.git",
            "/srv/checkouts/peertube",
            "file://srv/checkouts/peertube",
            "https:///peertube.git",
        ):
            with self.subTest(repository=repository):
                self.assertIn(
                    "services.peertube.fork.repository",
                    refusal(build(repository=repository)),
                )

    def test_an_address_with_credentials_is_refused_without_repeating_them(
        self,
    ) -> None:
        for repository in (
            f"https://bot:{SECRET}@git.example/peertube.git",
            f"https://{SECRET}@git.example/peertube.git",
            f"https://git.example/peertube.git?access_token={SECRET}",
            f"https://bot:pa/{SECRET}@git.example/peertube.git",
            f"file:///srv/{SECRET}@git.example/peertube.git",
        ):
            with self.subTest(form=repository.replace(SECRET, "***")):
                message = refusal(build(repository=repository))
                self.assertIn("services.peertube.fork.repository", message)
                self.assertNotIn(SECRET, message)

    def test_the_version_names_the_upstream_release_the_fork_is_based_on(self) -> None:
        for version in ("audio-tracks", "latest", "production-trixie"):
            with self.subTest(version=version):
                self.assertIn(
                    "services.peertube.version",
                    refusal({**FORK_IMAGE, "version": version}),
                )

    def test_a_migration_version_below_the_release_is_refused(self) -> None:
        for migration in (1209, "0", "-1", "latest"):
            with self.subTest(migration=migration):
                self.assertIn(
                    "services.peertube.fork.migration_version",
                    refusal(build(migration_version=migration)),
                )

    def test_the_upstream_image_declares_no_fork_migrations(self) -> None:
        self.assertIn(
            "services.peertube.fork.migration_version",
            refusal({**UPSTREAM, "fork": {"migration_version": 1225}}),
        )

    def test_whitespace_in_a_value_is_refused(self) -> None:
        fork = FORK_BUILD["fork"]
        for key in ("repository", "commit", "migration_version"):
            for value in (f" {fork[key]}", f"{fork[key]} ", f"{fork[key]}\n"):
                with self.subTest(key=key, value=value):
                    self.assertIn(
                        f"services.peertube.fork.{key} must not contain whitespace",
                        refusal(build(**{key: value})),
                    )
        for key in ("image", "version"):
            with self.subTest(key=key):
                self.assertIn(
                    f"services.peertube.{key} must not contain whitespace",
                    refusal({**FORK_IMAGE, key: f"{FORK_IMAGE[key]} "}),
                )

    def test_the_checkout_takes_its_source_from_the_fork_keys_only(self) -> None:
        other = f"https://git.example/{SECRET}.git"
        for name, peertube in (
            ("upstream", UPSTREAM),
            ("image", FORK_IMAGE),
            ("build", FORK_BUILD),
        ):
            for key, value, source in (
                ("url", other, "repository"),
                ("ref", "main", "commit"),
            ):
                with self.subTest(image=name, key=key):
                    message = refusal_of_checkout(peertube, {key: value})
                    self.assertIn(f"services.stack.checkout.{key}", message)
                    self.assertIn(f"services.peertube.fork.{source}", message)
                    self.assertNotIn(SECRET, message)

    def test_the_keys_between_the_fork_and_the_checkout_are_checked(self) -> None:
        for key, value, source in (
            ("repository", f"https://git.example/{SECRET}.git", "repository"),
            ("ref", "main", "commit"),
        ):
            with self.subTest(key=key):
                message = refusal({**FORK_BUILD, key: value})
                self.assertIn(f"services.peertube.{key}", message)
                self.assertIn(f"services.peertube.fork.{source}", message)
                self.assertNotIn(SECRET, message)

    def test_every_problem_is_named_at_once(self) -> None:
        message = refusal(build(repository="", commit="main"))
        self.assertIn("services.peertube.fork.repository", message)
        self.assertIn("services.peertube.fork.commit", message)


if __name__ == "__main__":
    unittest.main()
