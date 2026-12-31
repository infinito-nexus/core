from __future__ import annotations

import copy
import json
import unittest

from ansible.errors import AnsibleFilterError
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
TASKS = load_yaml_any(str(ROLE / "tasks" / "tracing.yml"), default_if_missing=[])
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})

filter_loader.add_directory(str(ROLE / "filter_plugins"))

SERVER_DEFAULTS = {"ansi": False, "multiline": False, "lossy": False, "enable": True}
DEFAULT_LOG = {
    **SERVER_DEFAULTS,
    "id": "log",
    "@type": "Log",
    "path": "/var/log/stalwart",
    "prefix": "stalwart.log",
    "rotate": "daily",
    "level": "info",
    "eventsPolicy": "exclude",
    "events": {},
}
BAN_TRACER = {
    **SERVER_DEFAULTS,
    "id": "ban",
    "@type": "Stdout",
    "buffered": False,
    "level": "debug",
    "eventsPolicy": "include",
    "events": {"security.scan-ban": True, "auth.failed": True},
}
JOURNAL = {**SERVER_DEFAULTS, "id": "journal", "@type": "Journal", "level": "info"}
EVENT_LEVELS = {
    "auth.failed": "debug",
    "auth.token-expired": "debug",
    "auth.credential-expired": "debug",
    "security.scan-ban": "info",
}
RANKS = ("trace", "debug", "info", "warn", "error")


def _render(template: str, **variables):
    templar = Templar(loader=DataLoader(), variables={**VARS, **variables})
    return templar.template(_trust_as_template(template))


class _Registry:
    def __init__(self, tracers: list[dict], levels: list[dict] = ()):
        self.records = {
            "Tracer": copy.deepcopy(tracers),
            "EventTracingLevel": copy.deepcopy(list(levels)),
        }

    def answer(self, calls: list) -> dict:
        responses = []
        for method, arguments, call_id in calls:
            name, action = method.removeprefix("x:").split("/")
            records = self.records[name]
            if action == "set":
                for key, record in arguments.get("create", {}).items():
                    records.append({**record, "id": f"new-{key}"})
                for record in records:
                    record.update(arguments.get("update", {}).get(record["id"], {}))
                records[:] = [
                    r for r in records if r["id"] not in arguments.get("destroy", [])
                ]
            responses.append([method, {"list": copy.deepcopy(records)}, call_id])
        return {"methodResponses": responses}

    def outputs(self, event: str) -> list[str]:
        level = next(
            (
                record["level"]
                for record in self.records["EventTracingLevel"]
                if record["event"] == event
            ),
            EVENT_LEVELS[event],
        )
        return [
            tracer["@type"]
            for tracer in self.records["Tracer"]
            if tracer["enable"]
            and RANKS.index(level) >= RANKS.index(tracer["level"])
            and (event in tracer.get("events", {}))
            is (tracer.get("eventsPolicy") == "include")
        ]


def _deploy(registry: _Registry) -> list:
    listing, facts, change = TASKS
    answer = registry.answer(
        json.loads(_render(listing["vars"]["stalwart_jmap_body"]))["methodCalls"]
    )
    calls = _render(
        facts["ansible.builtin.set_fact"]["stalwart_tracing_calls"],
        stalwart_jmap=answer,
    )
    if not _render("{{ " + change["when"] + " }}", stalwart_tracing_calls=calls):
        return []
    body = _render(
        change["block"][0]["vars"]["stalwart_jmap_body"], stalwart_tracing_calls=calls
    )
    registry.answer(json.loads(body)["methodCalls"])
    return calls


class TestStalwartTracingPlan(unittest.TestCase):
    def _settled(self, *tracers, levels=()) -> _Registry:
        registry = _Registry(list(tracers), levels)
        self.assertTrue(_deploy(registry))
        self.assertEqual(_deploy(registry), [], "the second run changes nothing")
        return registry

    def test_every_event_is_written_once_and_to_the_container_output(self):
        for state, tracers in {
            "new installation": [DEFAULT_LOG],
            "deployed before": [{**DEFAULT_LOG, "path": "/var/lib"}, BAN_TRACER],
            "no tracer": [],
            "console switched off": [{**BAN_TRACER, "enable": False}],
            "two consoles": [BAN_TRACER, {**BAN_TRACER, "id": "second"}],
        }.items():
            with self.subTest(state=state):
                registry = self._settled(*tracers)
                for event in EVENT_LEVELS:
                    self.assertEqual(registry.outputs(event), ["Stdout"], event)

    def test_a_deployed_instance_ends_like_a_new_one(self):
        def state(registry):
            return [
                {key: tracer[key] for key in VARS["STALWART_CONSOLE_TRACER"]}
                for tracer in registry.records["Tracer"]
            ], [
                (record["event"], record["level"])
                for record in registry.records["EventTracingLevel"]
            ]

        self.assertEqual(
            state(self._settled(DEFAULT_LOG)),
            state(self._settled(DEFAULT_LOG, BAN_TRACER)),
        )

    def test_the_console_tracer_is_changed_in_place(self):
        registry = self._settled(DEFAULT_LOG, BAN_TRACER)
        self.assertEqual([t["id"] for t in registry.records["Tracer"]], ["ban"])

    def test_a_tracer_of_another_type_stays(self):
        registry = self._settled(DEFAULT_LOG, JOURNAL)
        self.assertIn(JOURNAL, registry.records["Tracer"])

    def test_a_level_someone_changed_is_set_back(self):
        own = {"id": "own", "event": "security.scan-ban", "level": "warn"}
        for event in ("auth.failed", "auth.token-expired", "auth.credential-expired"):
            with self.subTest(event=event):
                changed = {"id": "changed", "event": event, "level": "disable"}
                registry = self._settled(BAN_TRACER, levels=[own, changed])
                self.assertEqual(
                    registry.records["EventTracingLevel"][:2],
                    [own, {**changed, "level": "info"}],
                )
                self.assertEqual(registry.outputs(event), ["Stdout"])

    def test_an_answer_without_records_is_refused(self):
        plan = filter_loader.get("stalwart_tracing_plan").j2_function
        for tracers, levels in (({}, []), ([{"@type": "Log"}], []), ([], None)):
            with (
                self.subTest(tracers=tracers, levels=levels),
                self.assertRaises(AnsibleFilterError),
            ):
                plan(
                    tracers,
                    levels,
                    VARS["STALWART_CONSOLE_TRACER"],
                    VARS["STALWART_REFUSED_SIGN_IN_LEVEL"],
                )


if __name__ == "__main__":
    unittest.main()
