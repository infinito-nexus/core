"""Every MCP surface the proxy can serve publicly has its edge-limit zones declared.

A public MCP location carries ``limit_req zone=mcp_<app>_req`` and
``limit_conn mcp_<app>_conn``. Those zones exist only once
``mcp_edge_limits.yml`` has written ``mcp-<app>.conf`` into the http-level
include directory. A vhost naming an undeclared zone fails ``nginx -t`` and
with it the reload of the shared openresty, for every application on the host.

A role is covered when its own tasks include the step, or when the svc-stack
front batch that serves its vhosts includes it. Opt out with
``# nocheck: mcp-edge-limits <reason>`` in the head of ``meta/mcp.yml``.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.annotations.suppress import is_suppressed_in_head
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_MCP,
    ROLE_FILE_META_SERVICES,
)

from . import PROJECT_ROOT
from .test_stack_batch_admission import _targets, _yml_files
from .test_stack_bridge import _declares_stack, _tasks
from .test_stack_guard import _role

EDGE_LIMITS = "roles/sys-svc-webserver-core/tasks/utils/mcp_edge_limits.yml"
STACK_FRONT = Path("roles/svc-stack/tasks/batch/front.yml")
SERVED_IMPLEMENTATIONS = frozenset({"adapter", "native", "plugin"})
RULE = "mcp-edge-limits"


def servable(mcp: object) -> bool:
    """Args:
        mcp: the parsed ``meta/mcp.yml`` of a role.

    Returns:
        whether the proxy can serve its endpoint publicly: an endpoint path,
        and either ``exposure: public`` or a server an inventory can flip to
        public.
    """
    if not isinstance(mcp, dict):
        return False
    endpoint = mcp.get("endpoint")
    if not (isinstance(endpoint, dict) and endpoint.get("path")):
        return False
    return (
        mcp.get("exposure") == "public"
        or mcp.get("implementation") in SERVED_IMPLEMENTATIONS
    )


def _includes_edge_limits(paths: list[Path]) -> bool:
    return any(
        target == EDGE_LIMITS
        for path in paths
        for task in _tasks(load_yaml_any(str(path), default_if_missing=[]))
        for target in _targets(task)
    )


def unlimited_surfaces(root: Path) -> list[str]:
    """Args:
        root: the repository root.

    Returns:
        the roles with a domain, and so a vhost, whose MCP surface can be
        served publicly while nothing on their path to the vhost declares its
        edge-limit zones.
    """
    front_declares = _includes_edge_limits([root / STACK_FRONT])
    found = []
    for role_dir in sorted((root / "roles").iterdir()):
        mcp_path = role_dir / ROLE_FILE_META_MCP
        if not (mcp_path.is_file() and (role_dir / ROLE_FILE_META_DOMAINS).is_file()):
            continue
        if not servable(load_yaml_any(str(mcp_path), default_if_missing={})):
            continue
        if is_suppressed_in_head(read_text(str(mcp_path)).splitlines(), RULE):
            continue
        if front_declares and _declares_stack(role_dir):
            continue
        if _includes_edge_limits(_yml_files(role_dir / "tasks")):
            continue
        found.append(role_dir.name)
    return found


PUBLIC_MCP = "endpoint:\n  path: /mcp\nexposure: public\n"
INTERNAL_ADAPTER = (
    "endpoint:\n  path: /mcp\nexposure: internal\nimplementation: adapter\n"
)
STACK = "stack:\n  enabled: true\n  shared: true\n"
DOMAINS = "canonical: app.example\n"
INCLUDE = f"- include_tasks: \"{{{{ lookup('path_absolute', '{EDGE_LIMITS}') }}}}\"\n"


def _scratch(root: Path, front: str) -> None:
    _role(root, "svc-stack", {"tasks/batch/front.yml": front})


def _surface(root: Path, name: str, mcp: str, files: dict[str, str]) -> None:
    _role(
        root, name, {ROLE_FILE_META_MCP: mcp, ROLE_FILE_META_DOMAINS: DOMAINS, **files}
    )


class TestMcpEdgeLimitsDeclared(unittest.TestCase):
    def test_every_servable_surface_declares_its_zones(self) -> None:
        found = unlimited_surfaces(PROJECT_ROOT)
        self.assertEqual(
            found,
            [],
            "these roles can serve an MCP endpoint publicly, but neither their "
            f"tasks nor the svc-stack front batch include {EDGE_LIMITS}; the "
            "vhost would name an undeclared limit_req/limit_conn zone and break "
            "the shared openresty reload",
        )

    def test_a_stack_role_is_covered_only_while_the_front_batch_declares(self) -> None:
        cases = {"without": ("---\n", ["web-app-open"]), "with": (INCLUDE, [])}
        for label, (front, expected) in cases.items():
            with self.subTest(front_batch=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _scratch(root, front)
                _surface(
                    root,
                    "web-app-open",
                    INTERNAL_ADAPTER,
                    {ROLE_FILE_META_SERVICES: STACK},
                )
                self.assertEqual(unlimited_surfaces(root), expected)

    def test_a_role_outside_the_stack_must_include_the_step_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _scratch(root, INCLUDE)
            _surface(root, "web-app-bare", PUBLIC_MCP, {})
            _surface(root, "web-app-own", PUBLIC_MCP, {"tasks/00_core.yml": INCLUDE})
            self.assertEqual(unlimited_surfaces(root), ["web-app-bare"])

    def test_a_role_without_a_domain_renders_no_vhost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _scratch(root, "---\n")
            _role(root, "svc-db-headless", {ROLE_FILE_META_MCP: PUBLIC_MCP})
            self.assertEqual(unlimited_surfaces(root), [])

    def test_a_surface_without_an_endpoint_is_not_servable(self) -> None:
        self.assertFalse(servable({"exposure": "public"}))
        self.assertFalse(
            servable({"endpoint": {"path": "/mcp"}, "exposure": "internal"})
        )
        self.assertTrue(
            servable({"endpoint": {"path": "/mcp"}, "implementation": "plugin"})
        )


if __name__ == "__main__":
    unittest.main()
