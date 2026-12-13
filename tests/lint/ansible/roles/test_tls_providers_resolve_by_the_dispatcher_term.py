from __future__ import annotations

import re
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

DISPATCHER = f"roles/sys-front-tls/{ROLE_FILE_VARS_MAIN}"
PROVIDERS = "roles/sys-front-tls-"
DISPATCHED = re.compile(r"^tls_mode_effective:.*lookup\('tls',\s*(\w+)", re.MULTILINE)
LOOKUP = re.compile(r"lookup\('(?:tls|cert)',\s*(\w+)")


def provider_texts() -> dict[str, str]:
    """
    Returns:
        The text of the TLS dispatcher's vars file and of every YAML file of
        every ``sys-front-tls-*`` provider role, by path relative to the
        repository.
    """
    texts = {}
    for path in iter_project_files(extensions=(".yml",), exclude_tests=True):
        relative = Path(path).relative_to(PROJECT_ROOT).as_posix()
        if relative == DISPATCHER or relative.startswith(PROVIDERS):
            texts[relative] = read_text(path)
    return texts


def provider_terms(texts: dict[str, str]) -> list[tuple[str, str]]:
    """
    Args:
        texts: file text by relative path, as :func:`provider_texts` returns.

    Returns:
        ``(path, term)`` of every tls or cert lookup a provider file makes.
    """
    return [
        (relative, term)
        for relative, text in sorted(texts.items())
        if relative.startswith(PROVIDERS)
        for term in LOOKUP.findall(text)
    ]


def dispatcher_term(texts: dict[str, str]) -> str:
    """
    Args:
        texts: file text by relative path, holding the dispatcher's vars file.

    Returns:
        The term the dispatcher resolves the TLS mode of a vhost by.
    """
    match = DISPATCHED.search(texts[DISPATCHER])
    if match is None:
        raise AssertionError(f"{DISPATCHER}: tls_mode_effective is no tls lookup")
    return match.group(1)


def foreign_terms(texts: dict[str, str]) -> list[tuple[str, str]]:
    """
    Args:
        texts: file text by relative path.

    Returns:
        The provider lookups that resolve by another term than the dispatcher.
    """
    wanted = dispatcher_term(texts)
    return [(path, term) for path, term in provider_terms(texts) if term != wanted]


class TestTlsProvidersResolveByTheDispatcherTerm(unittest.TestCase):
    def test_every_provider_lookup_uses_the_term_the_dispatcher_chose_by(self):
        dispatcher = read_text(str(PROJECT_ROOT / DISPATCHER))
        self.assertEqual(
            {term for _, term in provider_terms(provider_texts())},
            {dispatcher_term({DISPATCHER: dispatcher})},
        )

    def test_negative_control_a_provider_resolving_by_the_application_is_caught(self):
        dispatcher = "tls_mode_effective: \"{{ lookup('tls', domain, 'mode') }}\"\n"
        fine = "_tls: \"{{ lookup('tls', domain) }}\"\n"
        wrong = "_tls: \"{{ lookup('tls', application_id) }}\"\n"
        planted = f"{PROVIDERS}b/{ROLE_FILE_TASKS_MAIN}"
        self.assertEqual(
            foreign_terms(
                {DISPATCHER: dispatcher, f"{PROVIDERS}a/{ROLE_FILE_TASKS_MAIN}": fine}
            ),
            [],
        )
        self.assertEqual(
            foreign_terms({DISPATCHER: dispatcher, planted: wrong}),
            [(planted, "application_id")],
        )


if __name__ == "__main__":
    unittest.main()
