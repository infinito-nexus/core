"""Install kubeconform via GitHub-release prebuilt binary."""

from __future__ import annotations

import os
import platform
import tarfile
import tempfile
from pathlib import Path

from utils.install.github_release import download_release_asset
from utils.install.lint.pinned import resolve_release
from utils.install.primitives import (
    ensure_dir_on_path,
    install_with_optional_sudo,
    log,
    which,
)

# nocheck: environ-get-default  contributor tooling, never deployed: no inventory or image declares KUBECONFORM_INSTALL_DIR, it only lets a workstation without write access to /usr/local/bin redirect the binary
_DEFAULT_INSTALL_DIR = os.environ.get("KUBECONFORM_INSTALL_DIR", "/usr/local/bin")
_OS = {"Linux": "linux", "Darwin": "darwin"}
_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


def _platform() -> str:
    system, machine = platform.system(), platform.machine().lower()
    if system not in _OS or machine not in _ARCH:
        raise RuntimeError(
            f"Unsupported platform for the kubeconform binary: {system}/{machine}"
        )
    return f"{_OS[system]}-{_ARCH[machine]}"


def _install_binary() -> None:
    slug, version = resolve_release("kubeconform")
    archive_name = f"kubeconform-{_platform()}.tar.gz"
    url = f"https://github.com/{slug}/releases/download/v{version}/{archive_name}"

    log(f"Installing kubeconform v{version} from GitHub releases")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        archive_path = tmp_path / archive_name
        download_release_asset(url, str(archive_path))

        with tarfile.open(archive_path) as tar:
            tar.extract("kubeconform", tmpdir, filter="data")

        install_with_optional_sudo(["install", "-d", _DEFAULT_INSTALL_DIR])
        dst = str(Path(_DEFAULT_INSTALL_DIR) / "kubeconform")
        install_with_optional_sudo(
            ["install", "-m", "0755", str(tmp_path / "kubeconform"), dst]
        )


def ensure() -> None:
    if which("kubeconform"):
        return

    log("Missing command 'kubeconform'. Installing official prebuilt binary.")
    _install_binary()
    ensure_dir_on_path(_DEFAULT_INSTALL_DIR)

    if not which("kubeconform"):
        raise RuntimeError(
            "Command 'kubeconform' is still unavailable after installation."
        )
