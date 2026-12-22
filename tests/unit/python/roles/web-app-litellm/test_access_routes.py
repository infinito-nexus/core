from __future__ import annotations

import unittest

from tests.utils.nginx_access import locations, render, select, stub_lookup
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_ROUTES

ROUTES = load_yaml_any(
    str(PROJECT_ROOT / "roles/web-app-litellm" / ROLE_FILE_META_ROUTES)
)
SLOT = "roles/sys-svc-proxy/templates/access/vhost.conf.j2"
API_PATHS = (
    "/v1/chat/completions",
    "/v1/models",
    "/chat/completions",
    "/embeddings",
    "/models",
    "/responses",
    "/engines/gpt/completions",
    "/openai/deployments/gpt/chat/completions",
    "/v2/rerank",
    "/anthropic/v1/messages",
    "/gemini/v1beta/models",
    "/assistants",
    "/threads",
    "/batches",
    "/files",
    "/realtime",
    "/mcp/",
    "/health/readiness",
)
PUBLIC_PATHS = (
    "/",
    "/ui/",
    "/sso/key/generate",
    "/login",
    "/fallback/login",
    "/.well-known/litellm-ui-config",
    "/litellm/.well-known/litellm-ui-config",
    "/get/ui_settings",
    "/key/generate",
    "/v2/key/info",
    "/user/info",
    "/team/list",
    "/model/info",
    "/v2/model/info",
    "/spend/logs",
    "/global/spend",
)


def guarded_classes(routes) -> dict[str, str]:
    """
    Args:
        routes: the role's ``routes`` topic.

    Returns:
        Path mapped to the class of the location nginx selects; an empty
        class admits whatever the server scope admits.
    """
    lookup = stub_lookup(routes=routes)
    root = lookup("access_routes", "web-app-litellm", "default")["root"]
    found = locations(render(SLOT, lookup, front_proxy_vhost={"key": "default"}))
    classes = {}
    for path in (*API_PATHS, *PUBLIC_PATHS):
        selected = select(["/", *found], path)
        if selected == "/":
            classes[path] = root
            continue
        guard = " ".join(found[selected])
        classes[path] = (
            guard.split("$access_", 1)[1].split()[0] if "$access_" in guard else ""
        )
    return classes


class TestLiteLLMAccessRoutes(unittest.TestCase):
    def test_every_path_outside_the_ui_is_internal(self) -> None:
        classes = guarded_classes(ROUTES)
        for path in API_PATHS:
            with self.subTest(path=path):
                self.assertEqual(classes[path], "internal")

    def test_the_ui_sso_and_management_paths_stay_public(self) -> None:
        classes = guarded_classes(ROUTES)
        for path in PUBLIC_PATHS:
            with self.subTest(path=path):
                self.assertEqual(classes[path], "")

    def test_the_route_check_catches_a_missing_gateway_root(self) -> None:
        broken = {"paths": {k: v for k, v in ROUTES["paths"].items() if k != "gateway"}}
        self.assertEqual(guarded_classes(broken)["/v2/rerank"], "")


if __name__ == "__main__":
    unittest.main()
