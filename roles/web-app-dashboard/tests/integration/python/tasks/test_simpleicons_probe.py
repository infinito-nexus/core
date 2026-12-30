# covers: roles/web-app-dashboard/tasks/_simpleicons_probe.yml roles/web-app-dashboard/vars/main.yml roles/web-app-dashboard/filter_plugins/** roles/sys-svc-compose/tasks/utils/** roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/sys-svc-compose/tests/integration/python/fixtures/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import threading
import unittest
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.modes import COMPOSE, KUBERNETES

from ._play import PLAYBOOK, app, outcome

if TYPE_CHECKING:
    from collections.abc import Callable

ROLE = "web-app-dashboard"
ICONS = "web-svc-simpleicons"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks/_simpleicons_probe.yml"
READY = "HEAD /keycloak.svg"
KNOWN = (READY, "HEAD /gitea.svg")


def probed(
    mode: str, titles: list[str], status: Callable[[str], int]
) -> tuple[Any, list[str]]:
    """
    Args:
        mode: the deployment mode.
        titles: the titles of the cards.
        status: the answer of Simple Icons to a request.

    Returns:
        The status per card, and what Simple Icons was asked.
    """
    with app(status) as (port, asked):
        found = outcome(
            ROLE,
            [{"ansible.builtin.include_tasks": str(TASKS)}],
            mode,
            "simpleicons",
            {
                "portfolio_cards": [{"title": title} for title in titles],
                "applications": {
                    ICONS: {
                        "services": {
                            "simpleicons": {"ports": {"internal": {"http": port}}}
                        }
                    }
                },
            },
            "dashboard_simpleicons_probe.status",
        )
        return found, list(asked)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestSimpleIconsProbe(unittest.TestCase):
    def test_each_card_learns_whether_its_icon_exists(self) -> None:
        for mode in (COMPOSE, KUBERNETES):
            with self.subTest(mode=mode):
                found, asked = probed(
                    mode,
                    ["Gitea", "Unknown"],
                    lambda request: 200 if request in KNOWN else 404,
                )
                self.assertEqual({"gitea": 200, "unknown": 404}, found)
                self.assertEqual([*KNOWN, "HEAD /unknown.svg"], asked)

    def test_a_pod_that_stays_silent_is_asked_again(self) -> None:
        first, over = threading.Event(), threading.Event()
        self.addCleanup(over.set)

        def status(_request: str) -> int:
            if not first.is_set():
                first.set()
                over.wait(40)
            return 200

        found, asked = probed(KUBERNETES, ["Gitea"], status)
        self.assertEqual({"gitea": 200}, found)
        self.assertEqual([READY, *KNOWN], asked)


if __name__ == "__main__":
    unittest.main()
