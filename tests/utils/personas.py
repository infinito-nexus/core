"""Test-only persona accounts and the surfaces allowed to read them."""

from __future__ import annotations

from utils.tests.layout import below_tests

TEST_PERSONA_USERS = ("biber", "mapache")

TEST_SURFACE_BASENAMES = ("playwright.env.j2", "test.env.j2")


def is_test_surface(rel_path: str) -> bool:
    """Whether a path may read a test persona.

    Args:
        rel_path: repository-relative POSIX path.

    Returns:
        True for every test and for the Playwright and CLI test surfaces.
    """
    return (
        bool(below_tests(rel_path))
        or rel_path.startswith("roles/test-")
        or rel_path.rsplit("/", 1)[-1] in TEST_SURFACE_BASENAMES
    )
