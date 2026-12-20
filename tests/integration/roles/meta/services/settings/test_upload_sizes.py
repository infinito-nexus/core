from __future__ import annotations

import unittest

from ansible.module_utils.common.text.formatters import human_to_bytes

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVER, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"


def upload_violations(services: dict) -> list[str]:
    """
    Args:
        services: the parsed ``meta/services.yml`` of one role.

    Returns:
        One message per unparsable size or per limit above ``upload.max_size``.
    """
    problems = []
    for entity, entry in services.items():
        upload = entry.get("upload") if isinstance(entry, dict) else None
        if not isinstance(upload, dict):
            continue
        sizes = {}
        for key, value in upload.items():
            try:
                sizes[key] = human_to_bytes(str(value))
            except ValueError:
                problems.append(f"{entity}.upload.{key}: '{value}' is no size")
        ceiling = sizes.get("max_size")
        if not ceiling:
            continue
        for key, size in sizes.items():
            if key != "max_size" and size > ceiling:
                problems.append(
                    f"{entity}.upload.{key} ({upload[key]}) exceeds "
                    f"upload.max_size ({upload['max_size']})"
                )
    return problems


class TestUploadSizes(unittest.TestCase):
    def test_limits_parse_and_stay_below_max_size(self) -> None:
        problems = []
        for path in sorted(ROLES_DIR.glob(f"*/{ROLE_FILE_META_SERVICES}")):
            services = load_yaml_any(str(path)) or {}
            problems += [
                f"{path.relative_to(PROJECT_ROOT)}: {problem}"
                for problem in upload_violations(services)
            ]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_violation_detection(self) -> None:
        self.assertEqual(
            upload_violations(
                {
                    "app": {"upload": {"max_size": "10M", "photo_max_size": "20M"}},
                    "free": {"upload": {"max_size": 0, "file_max_size": "1G"}},
                    "bad": {"upload": {"max_size": "lots"}},
                }
            ),
            [
                "app.upload.photo_max_size (20M) exceeds upload.max_size (10M)",
                "bad.upload.max_size: 'lots' is no size",
            ],
        )

    def test_no_retired_server_body_size(self) -> None:
        offenders = [
            str(path.relative_to(PROJECT_ROOT))
            for path in sorted(ROLES_DIR.glob(f"*/{ROLE_FILE_META_SERVER}"))
            if "client_max_body_size" in (load_yaml_any(str(path)) or {})
        ]
        self.assertEqual(
            offenders,
            [],
            "move client_max_body_size to services.<entity>.upload.max_size",
        )


if __name__ == "__main__":
    unittest.main()
