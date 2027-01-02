from __future__ import annotations

import copy
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

ENGINE = "svc-ai-libretranslate-engine"
FRONT = "web-svc-libretranslate"
ENGINE_SERVICE = "libretranslate-engine"
FRONT_SERVICE = "libretranslate"
ENGINE_FLAG = f"{{{{ '{ENGINE}' in group_names }}}}"
IMAGE = "libretranslate/libretranslate"
ROLES = PROJECT_ROOT / "roles"
DOCKERFILES = ("files/Dockerfile", "templates/Dockerfile.j2")
SELECTION = ("load_only", "directions", "model_store", "loading_model", "gpu")
STORE_READS = ("libretranslate_store(", "cache_artefacts")


def _services(role: str) -> dict:
    return copy.deepcopy(load_yaml(str(ROLES / role / ROLE_FILE_META_SERVICES)))


def _front() -> dict:
    base = ROLES / FRONT
    return {
        "services": _services(FRONT),
        "variants": copy.deepcopy(load_yaml_any(str(base / ROLE_FILE_META_VARIANTS))),
        "vars": read_text(str(base / ROLE_FILE_VARS_MAIN)),
        "compose": read_text(str(base / ROLE_FILE_TEMPL_COMPOSE)),
        "dockerfiles": [path for path in DOCKERFILES if (base / path).is_file()],
    }


def _image_roles(applications: dict) -> set[str]:
    return {
        role
        for role, config in applications.items()
        for service in (config.get("services") or {}).values()
        if isinstance(service, dict) and service.get("image") == IMAGE
    }


def _engine_pins(front: dict) -> list[dict]:
    return [
        (variant.get("services") or {}).get(ENGINE_SERVICE) or {}
        for variant in front["variants"]
    ]


def _container_findings(front: dict) -> list[str]:
    own = front["services"][FRONT_SERVICE]
    consumed = front["services"].get(ENGINE_SERVICE) or {}
    checks = (
        (
            own.get("image") == IMAGE or own.get("custom"),
            "the front runs a LibreTranslate container",
        ),
        (
            front["dockerfiles"] or "build.yml.j2" in front["compose"],
            "the front builds an image",
        ),
        (any(key in own for key in SELECTION), "the front keeps a model selection"),
        (
            any(read in front["vars"] for read in STORE_READS),
            "the front reads the model store",
        ),
        (
            consumed.get("mandatory") is not True
            or consumed.get("enabled") != ENGINE_FLAG
            or consumed.get("shared") != ENGINE_FLAG,
            "the front does not consume the engine",
        ),
        (
            any(
                pin.get(flag) is not True
                for pin in _engine_pins(front)
                for flag in ("enabled", "shared")
            ),
            "a variant deploys the front without the engine",
        ),
    )
    return [finding for failed, finding in checks if failed]


class TestLibretranslateFront(unittest.TestCase):
    def test_the_front_runs_no_libretranslate_and_builds_nothing(self) -> None:
        self.assertEqual(_container_findings(_front()), [])

    def test_the_guard_reports_a_front_that_runs_libretranslate_again(self) -> None:
        front = _front()
        own = front["services"][FRONT_SERVICE]
        own.update(image=IMAGE, custom=True, load_only=[], model_store=True)
        front["dockerfiles"] = list(DOCKERFILES[:1])
        front["vars"] += "LIBRETRANSLATE_STORE: '{{ x | libretranslate_store() }}'\n"
        front["services"][ENGINE_SERVICE]["mandatory"] = False
        _engine_pins(front)[-1]["enabled"] = False
        self.assertEqual(
            _container_findings(front),
            [
                "the front runs a LibreTranslate container",
                "the front builds an image",
                "the front keeps a model selection",
                "the front reads the model store",
                "the front does not consume the engine",
                "a variant deploys the front without the engine",
            ],
        )
        self.assertEqual(
            _image_roles({FRONT: {"services": {FRONT_SERVICE: own}}}), {FRONT}
        )


if __name__ == "__main__":
    unittest.main()
