"""The commands that build one version of the documentation and the progress they report."""

from __future__ import annotations

import re
import sys

_STEP = re.compile(
    r"^(reading sources|writing output|postprocess html)\.\.\. \[\s*(\d+)%\]"
)
_SPAN = {
    "reading sources": (10, 40),
    "writing output": (40, 60),
    "postprocess html": (60, 99),
}

APIDOC_EXCLUDED = ("tests", "roles", "library")
LIFECYCLE_MODULE = "cli.build.docs.lifecycle"
LIFECYCLE_SPOT = ("meta", "lifecycle.yml")
LIFECYCLE_DOC = ("docs", "contributing", "design", "role", "services", "lifecycle.md")
HEADER_TRUST_MODULE = "cli.build.docs.header_trust"
HEADER_TRUST_DOC = ("docs", "contributing", "design", "iam", "rbac.md")
OFFICIAL_MODULE = "cli.build.docs.readme.official"
OFFICIAL_FILE = "official_roles.json"


def _module(name, *args):
    return [sys.executable, "-P", "-m", name, *(str(arg) for arg in args)]


def _generator(name, *args):
    return _module(f"infinito_docs.generators.{name}", *args)


def _lifecycle_commands(src):
    """Args:
        src: checkout of the version to document.

    Returns:
        One argv list rendering the lifecycle diagram when ``src`` ships both
        ``meta/lifecycle.yml`` and the generator package, else none.
    """
    package = src.joinpath(*LIFECYCLE_MODULE.split("."), "__main__.py")
    if not src.joinpath(*LIFECYCLE_SPOT).is_file() or not package.is_file():
        return []
    return [_module(LIFECYCLE_MODULE, "--doc", src.joinpath(*LIFECYCLE_DOC))]


def _header_trust_commands(src):
    """Args:
        src: checkout of the version to document.

    Returns:
        One argv list rendering the header-trust table when ``src`` ships the
        generator package, whose commit also put the markers into
        ``rbac.md``, else none.
    """
    package = src.joinpath(*HEADER_TRUST_MODULE.split("."), "__main__.py")
    if not package.is_file():
        return []
    return [
        _module(
            HEADER_TRUST_MODULE,
            "--doc",
            src.joinpath(*HEADER_TRUST_DOC),
            "--roles-dir",
            src / "roles",
        )
    ]


def _official_commands(src):
    """Args:
        src: checkout of the version to document.

    Returns:
        One argv list writing the official roles the roles overview lists
        when ``src`` ships the generator module, else none.
    """
    module = src.joinpath(*OFFICIAL_MODULE.split(".")).with_suffix(".py")
    if not module.is_file():
        return []
    return [
        _module(
            OFFICIAL_MODULE,
            "--roles-dir",
            src / "roles",
            "--output-file",
            src / "generated" / OFFICIAL_FILE,
        )
    ]


def generate_commands(src):
    """Return the commands that prepare ``src`` for ``sphinx-build``.

    Args:
        src: checkout of the version to document.

    Returns:
        argv lists, in the order they must run.
    """
    generated = src / "generated"
    return [
        _apidoc_command(src, generated),
        *_index_commands(src, generated),
        *_reference_commands(src, generated),
        *_readme_commands(src),
        *_official_commands(src),
        *_lifecycle_commands(src),
        *_header_trust_commands(src),
    ]


def _apidoc_command(src, generated):
    return [
        sys.executable,
        "-m",
        "sphinx.ext.apidoc",
        "-f",
        "-o",
        str(generated / "modules"),
        str(src),
        *(str(src / name) for name in APIDOC_EXCLUDED),
    ]


def _index_commands(src, generated):
    return [
        _generator(
            "yaml_index",
            "--source-dir",
            src,
            "--output-file",
            generated / "yaml_index.rst",
        ),
        _generator(
            "ansible_roles",
            "--roles-dir",
            src / "roles",
            "--output-dir",
            generated / "roles",
        ),
        _generator(
            "index",
            "--roles-dir",
            generated / "roles",
            "--output-file",
            src / "roles" / "ansible_role_glosar.rst",
            "--caption",
            "Ansible Role Glossary",
        ),
        _generator(
            "roles_overview",
            "--roles-dir",
            src / "roles",
            "--output-file",
            generated / "roles_overview.json",
        ),
    ]


def _reference_commands(src, generated):
    return [
        _generator(
            "make_targets",
            "--makefile",
            src / "Makefile",
            "--output-file",
            generated / "make_targets.rst",
        ),
        _generator(
            "aliases",
            "--aliases-file",
            src / "aliases",
            "--output-file",
            generated / "aliases.rst",
        ),
        _generator(
            "cli_commands",
            "--cli-dir",
            src / "cli",
            "--output-file",
            generated / "cli_commands.rst",
        ),
        _generator(
            "integrations",
            "--roles-dir",
            src / "roles",
            "--output-dir",
            generated / "integrations",
        ),
        _generator(
            "licensing",
            "--roles-dir",
            src / "roles",
            "--output",
            generated / "licensing.rst",
        ),
        _generator("readmes", "--generated-dir", generated),
    ]


def _readme_commands(src):
    return [
        _module(
            "cli.build.docs.readme",
            "--override",
            "--roles-dir",
            src / "roles",
        ),
        _module(
            "cli.build.docs.readme.overview",
            "--readme",
            src / "README.md",
            "--roles-dir",
            src / "roles",
        ),
    ]


def progress_of(line, current):
    """Return the overall build progress after one line of Sphinx output.

    Args:
        line: a line of ``sphinx-build`` output.
        current: progress before this line, in percent.

    Returns:
        The new progress in percent; it never moves backwards.
    """
    match = _STEP.match(line)
    if not match:
        return current
    start, end = _SPAN[match.group(1)]
    return max(current, start + (end - start) * int(match.group(2)) // 100)
