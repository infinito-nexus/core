#!/usr/bin/env python3
"""
Usage:
    recover.py SETTINGS GENERATION [ROLE...] [--incomplete] [--no-safety-backup]

Exit codes:
    0: every chosen app holds what the generation saved, except what the output
        names.
    1: an app does not. The output names it, and whether it stays stopped.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]  # nocheck: project-root-import
sys.path.insert(0, str(_REPO_ROOT))

from utils.kubernetes.backup.cluster import Cluster  # noqa: E402
from utils.kubernetes.backup.errors import BackupError  # noqa: E402
from utils.kubernetes.backup.restore import Restore  # noqa: E402
from utils.kubernetes.backup.settings import load  # noqa: E402
from utils.recovery.base import DirectoryRecovery  # noqa: E402


class KubernetesRecovery(DirectoryRecovery):
    """
    Args:
        source_dir: the folder of a generation.
        settings: the file the deploy wrote. It names the cluster, and its
            folder stands for the live side.
        roles: the roles to restore, every saved one without any.
        is_incomplete_enough: whether an app comes back although the generation
            lacks a part of it, or holds one the cluster has no place for.
        service_backup: save the cluster before anything is replaced.
    """

    unit_pattern = "svc-bkp-kubernetes-2-local*.service"

    def __init__(
        self,
        source_dir: str,
        settings: Path,
        roles: list[str],
        *,
        is_incomplete_enough: bool,
        service_backup: bool,
    ) -> None:
        super().__init__(
            source_dir, str(settings.resolve().parent), service_backup=service_backup
        )
        self.settings = load(settings)
        self.roles = roles
        self.is_incomplete_enough = is_incomplete_enough

    def backup_target(self) -> None:
        try:
            super().backup_target()
        except subprocess.CalledProcessError as exc:
            raise SystemExit(
                "ERROR: the backup before the restore failed, and nothing was "
                f"replaced. journalctl --unit '{self.unit_pattern}' names the reason. "
                "After a restore that broke off, or when the state of now is worth "
                "nothing, go on with --no-safety-backup"
            ) from exc

    def restore(self) -> None:
        self.work.run(self.roles, is_incomplete_enough=self.is_incomplete_enough)
        print(
            f"OK: the cluster holds what {self.source_dir} saved, except what the "
            "lines above say stays"
        )

    def run(self) -> int:
        settings = self.settings
        cluster = Cluster(
            settings.kubectl, settings.answer_seconds, settings.copy_seconds
        )
        try:
            self.work = Restore(cluster, settings, self.source_dir, print)
            self.work.plan(self.roles, is_incomplete_enough=self.is_incomplete_enough)
            return super().run()
        except BackupError as exc:
            raise SystemExit(f"ERROR: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Replace volumes and databases of deployed apps with saved ones."
    )
    parser.add_argument("settings", type=Path, help="the file the deploy wrote")
    parser.add_argument("source_dir", help="the folder of a generation")
    parser.add_argument("roles", nargs="*", help="roles to restore, all without any")
    parser.add_argument(
        "--incomplete",
        action="store_true",
        help="restore an app even when the generation failed to save a part of it, was made after the cluster lost a volume, or holds a volume the cluster has no more",
    )
    parser.add_argument(
        "--no-safety-backup",
        action="store_true",
        help="skip the backup of the cluster before the restore (only when it holds nothing worth saving)",
    )
    args = parser.parse_args()
    return KubernetesRecovery(
        args.source_dir,
        args.settings,
        args.roles,
        is_incomplete_enough=args.incomplete,
        service_backup=not args.no_safety_backup,
    ).run()


if __name__ == "__main__":
    raise SystemExit(main())
