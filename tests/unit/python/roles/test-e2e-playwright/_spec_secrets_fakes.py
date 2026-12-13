from __future__ import annotations

import importlib.util
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import ROLE

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

FILES = ROLE / "files"
HELPER = FILES / "spec_secrets.py"
MASKER = FILES / "spec_secrets_mask.py"
MATCHER = FILES / "spec_secrets_match.py"
CONTAINER = FILES / "spec_secrets_container.py"
FILE_OPS = FILES / "spec_secrets_files.py"
SERVICES = ROLE / ROLE_FILE_META_SERVICES
PARENT_LINE = 'PARENT = Path("/tmp/infinito-playwright-spec-secrets")'
QUICK = ("REMOVAL_SECONDS = 30.0", "REMOVAL_SECONDS = 6.0")
CA_MODE = 0o644
SCRATCH = Path(tempfile.gettempdir()).resolve()
SCRATCH_OWNERS = sorted(
    {os.geteuid(), *(os.lstat(path).st_uid for path in (SCRATCH, *SCRATCH.parents))}
)
FOREIGN_UID = max(SCRATCH_OWNERS) + 1
PARENT_OWNERS = (
    "PARENT_UIDS = frozenset({0, TRUSTED_UID})\n",
    f"PARENT_UIDS = frozenset({{0, TRUSTED_UID, {', '.join(map(str, SCRATCH_OWNERS))}}})\n",
)
IMAGE = ":".join(
    re.search(pattern, read_text(str(SERVICES)), re.MULTILINE)[1]
    for pattern in (r"^\s*image:\s*(\S+)", r'^\s*version:\s*"([^"]+)"')
)
NAME = "infinito-playwright-c1"
TOUCH = "import pathlib, sys; pathlib.Path(sys.argv[1]).touch()"
STAGE_ENV = "APP_BASE_URL=https://example.test\nPLAYWRIGHT_TEST_TIMEOUT=60000\n"
STAGE_KEYS = "APP_BASE_URL\n"
VALUE = "Pa%\"s<w&r'd\\9X é \U0001f600 Sentinel-Value-9f3c abcdefghijklmnopqrstuvwxyz0123456789"
RAW = VALUE.encode()
WINDOW = 8
REDACTED = "<failure>***</failure>"
EXPECTED = {
    "stderr": "Error: ***",
    "junit": "<![CDATA[***]]>",
    "older report": "***",
}


def install(bin_dir: Path, root: Path, *replacements: tuple[str, str]) -> Path:
    """Copy the five helpers and the image pin into a dir, their parent moved below a scratch dir.

    Args:
        bin_dir: where the helpers go.
        root: the scratch dir.
        *replacements: pairs of text the masker, its file operations, the
            matcher and the container check together hold exactly once and
            its replacement, for a negative control; the removal bound is
            ``QUICK`` already, and
            ``PARENT_OWNERS`` adds the owners of the scratch dirs above,
            such as uid 65534 for ``/`` in a bubblewrap sandbox.

    Returns:
        The installed ``spec_secrets.py``.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    helper = bin_dir / HELPER.name
    helper.write_text(
        read_text(str(HELPER)).replace(
            PARENT_LINE, f'PARENT = Path("{root / "spec-secrets"}")'
        ),
        encoding="utf-8",
    )
    (bin_dir / SERVICES.name).write_text(read_text(str(SERVICES)), encoding="utf-8")
    sources = {
        path.name: read_text(str(path))
        for path in (MASKER, FILE_OPS, MATCHER, CONTAINER)
    }
    container = sources[CONTAINER.name]
    if container.count(PARENT_OWNERS[0]) != 1:
        raise AssertionError(
            f"the container check no longer holds {PARENT_OWNERS[0]!r}"
        )
    sources[CONTAINER.name] = container.replace(*QUICK).replace(*PARENT_OWNERS)
    for old, new in replacements:
        holders = [name for name, text in sources.items() if text.count(old) == 1]
        if len(holders) != 1 or sum(t.count(old) for t in sources.values()) != 1:
            raise AssertionError(f"the masker no longer holds {old!r} once")
        sources[holders[0]] = sources[holders[0]].replace(old, new)
    for name, text in sources.items():
        (bin_dir / name).write_text(text, encoding="utf-8")
    return helper


def load_from(bin_dir: Path, root: Path, *replacements: tuple[str, str]):
    """Install the helpers into a dir the caller keeps, then load the masker from it.

    Args:
        bin_dir: where the helpers go.
        root: the scratch dir.
        *replacements: pairs for ``install``.

    Returns:
        The module, with fresh copies of the helper, its file operations, the
        matcher and the container check, whose image pin stays readable
        while ``bin_dir`` is.
    """
    install(bin_dir, root, *replacements)
    sys.path.insert(0, str(bin_dir))
    for path in (HELPER, FILE_OPS, MATCHER, CONTAINER):
        sys.modules.pop(path.stem, None)
    try:
        spec = importlib.util.spec_from_file_location(
            "spec_secrets_mask", bin_dir / MASKER.name
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = [entry for entry in sys.path if entry != str(bin_dir)]
    return module


def load_masker(*replacements: tuple[str, str]):
    """Load the masker in this process, its pieces replaced for a control.

    Args:
        *replacements: pairs for ``install``.

    Returns:
        The module, with fresh copies of the helper and the matcher.
    """
    with tempfile.TemporaryDirectory() as tmp:
        return load_from(Path(tmp) / "bin", Path(tmp), *replacements)


def container_argv(root: Path, directory: Path) -> list[str]:
    """Stage a 0755 dir with an env file and its declared keys, then build the container command a run with spec secrets starts.

    Args:
        root: the scratch dir, which gets ``stage``.
        directory: the run directory.

    Returns:
        ``docker run`` named ``NAME`` with every option ``check_container``
        requires, the stage dir and its volume read-only, the reports into
        the run directory and ``IMAGE`` last.
    """
    stage = root / "stage"
    (stage / "volume").mkdir(parents=True, exist_ok=True)
    stage.chmod(0o755)
    (stage / ".env").write_text(STAGE_ENV, encoding="utf-8")
    (stage / ".env.keys").write_text(STAGE_KEYS, encoding="utf-8")
    mount = f"type=bind,src={directory},dst=/run/spec-secrets,readonly"
    return [
        "docker",
        "run",
        "--rm",
        "--log-driver=none",
        "--name",
        NAME,
        f"--cidfile={directory}/.cid",
        "--mount",
        mount,
        "--env-file",
        str(stage / ".env"),
        *("-e", "INFINITO_PLAYWRIGHT_NO_CAPTURE=true"),
        *("-e", "NO_COLOR=1", "-e", "FORCE_COLOR=0"),
        *("-v", f"{stage}:/e2e:ro", "-v", f"{stage}/volume:/volume:ro"),
        *("-v", f"{directory}/reports:/reports"),
        *("-w", "/e2e", IMAGE),
    ]


def caller_env() -> dict[str, str]:
    """Copy this process's environment for a masker, without the caller's Docker config.

    Returns:
        Every variable but ``DOCKER_CONFIG``, which ``check_docker_config``
        refuses unless root owns it; a test of that policy sets its own.
    """
    return {key: value for key, value in os.environ.items() if key != "DOCKER_CONFIG"}


def without_docker_config() -> AbstractContextManager:
    """Hide the caller's ``DOCKER_CONFIG`` from a container check in this process.

    Returns:
        A context manager that holds ``caller_env`` as the environment and
        restores the environment on exit.
    """
    return mock.patch.dict(os.environ, caller_env(), clear=True)


def scratch_text(path: Path) -> str:
    """Read a file a test wrote into its own scratch dir, fresh each time.

    Args:
        path: the file, which the masker may have rewritten since.

    Returns:
        Its text.
    """
    return path.read_text(encoding="utf-8")  # nocheck: cache-read


def edited(path: Path, *replacements: tuple[str, str]) -> str:
    """Read a file with pieces of it replaced, for a negative control.

    Args:
        path: the file.
        *replacements: pairs of text the file holds exactly once and its
            replacement.

    Returns:
        The changed text.
    """
    text = read_text(str(path))
    for old, new in replacements:
        if text.count(old) != 1:
            raise AssertionError(f"{path.name} no longer holds {old!r} once")
        text = text.replace(old, new)
    return text


def leaks(text: str, secret: str) -> bool:
    """Tell whether any piece of ``secret`` of ``WINDOW`` bytes or more shows.

    Args:
        text: masked output.
        secret: the text to look for pieces of.

    Returns:
        Whether such a piece shows, both cut as UTF-8.
    """
    raw, shown = secret.encode(), text.encode()
    return any(raw[at : at + WINDOW] in shown for at in range(len(raw) - WINDOW + 1))


def state_of(report: Path) -> str:
    """Tell what a published report shows.

    Args:
        report: the report in the reports dir.

    Returns:
        ``none`` when it was not published, else ``leaks``, ``masked`` for
        exactly ``REDACTED`` or ``other``, such as an empty file.
    """
    if not report.exists():
        return "none"
    text = scratch_text(report)
    if leaks(text, VALUE):
        return "leaks"
    return "masked" if text == REDACTED else "other"
