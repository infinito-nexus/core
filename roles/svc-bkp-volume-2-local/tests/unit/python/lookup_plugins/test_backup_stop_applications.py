# covers: roles/svc-bkp-volume-2-local/lookup_plugins/backup_stop_applications.py
import importlib
import unittest
from unittest.mock import MagicMock, patch

from tests.utils.recording_applications import RecordingApplications

STOPS = importlib.import_module(
    "roles.svc-bkp-volume-2-local.lookup_plugins.backup_stop_applications"
)


def service(stop_required=True, **flags):
    return {"image": "example", "backup": {"stop_required": stop_required}, **flags}


def listed(applications, deployed):
    """
    Args:
        applications: application id to its services, after the inventory.
        deployed: the application ids of the host.

    Returns:
        The backup list of that host.
    """
    lookup = STOPS.LookupModule()
    lookup._loader = lookup._templar = None
    merged = {name: {"services": services} for name, services in applications.items()}
    listing = MagicMock(run=lambda *_a, **_kw: [merged])
    with patch.object(STOPS.lookup_loader, "get", return_value=listing):
        return lookup.run([], variables={"group_names": deployed})[0]


class TestBackupList(unittest.TestCase):
    def test_a_deployed_application_is_named_whatever_its_switch_says(self):
        for enabled in (True, False, "true", "false", "off", ""):
            with self.subTest(enabled=enabled):
                self.assertEqual(
                    listed(
                        {
                            "web-app-mail": {"webmail": service(enabled=enabled)},
                            "web-app-chat": {"chat": service()},
                        },
                        ["web-app-mail", "web-app-chat"],
                    ),
                    ["web-app-chat", "web-app-mail"],
                )

    def test_an_application_that_no_backup_stops_is_not_named(self):
        applications = {
            "web-app-elsewhere": {"elsewhere": service()},
            "web-app-live": {"live": service(stop_required=False)},
            "web-app-consumer": {
                "store": {"enabled": True, "backup": {"stop_required": True}}
            },
        }
        self.assertEqual(listed(applications, ["web-app-live", "web-app-consumer"]), [])

    def test_only_the_deployed_applications_are_read(self):
        applications = RecordingApplications(
            {
                name: {"services": {"main": service()}}
                for name in ("web-app-here", "web-app-elsewhere")
            }
        )
        self.assertEqual(
            ["web-app-here"], STOPS.stop_applications(applications, ["web-app-here"])
        )
        self.assertEqual(["web-app-here"], applications.read)


if __name__ == "__main__":
    unittest.main()
