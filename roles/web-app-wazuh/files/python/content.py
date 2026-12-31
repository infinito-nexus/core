# nocheck: file-size  the deploy hands this file to `python3 -c` inside the manager's container, which holds no sibling module to import
"""Bring the decoders, rules and monitors of the roles into the manager.

The content passes the spaces draft, test and custom. The samples are read in
the space test, so a broken decoder never replaces one that works. Every
integration with rules gets one detector, which turns a line into a finding, and
every monitor counts lines over a while. Content of another author is never
changed, promoted or removed.

Stdin:
    One JSON object: ``url`` of the indexer, ``ca`` file, ``username`` and
    ``password`` of its administrator, ``timeout`` in seconds, ``author`` that
    marks the content as ours, ``root`` decoder, the minutes between two looks
    of a detector or monitor (``minutes``), how many monitors the manager may
    hold (``maximum``), ``integrations`` as
    ``utils/roles/applications/wazuh/content.py`` returns them, and ``messages``
    as ``plugins/lookup/wazuh_messages.py`` returns them.

Returns:
    ``CHANGED`` or ``OK`` on stdout. The exit code is 75 while the indexer or
    its Content Manager is still starting.

Raises:
    SystemExit: the Content Manager refused something or a sample is read
        differently.
"""

import base64
import http.client
import json
import ssl
import sys
import urllib.parse
from contextlib import contextmanager

MANAGER = "/_plugins/_content_manager"
DRAFT, TEST, CUSTOM = "draft", "test", "custom"
SPACES = (DRAFT, TEST, CUSTOM)
KINDS = ("integrations", "decoders", "rules")
MADE_BY_THE_MANAGER = ("id", "date", "modified", "mode")
METADATA = {
    "description": "",
    "documentation": "",
    "references": [],
    "supports": [],
}
POLICY = (
    "metadata",
    "root_decoder",
    "integrations",
    "filters",
    "enrichments",
    "enabled",
    "index_unclassified_events",
    "index_discarded_events",
)
WRITTEN_BY_US = ("metadata", "root_decoder", "integrations")
POLICY_METADATA = {
    "title": "Infinito.Nexus",
    "description": "Infinito.Nexus",
    "documentation": "",
    "references": [],
}
DETECTORS = "/_plugins/_security_analytics/detectors"
COPIES = "/_plugins/_security_analytics/rules/_search?pre_packaged=false"
MONITORS = "/_plugins/_alerting/monitors"
CHANNELS = "/_plugins/_notifications/configs"
MAIL_SERVER = "smtp_account"
SETTINGS = "/_cluster/settings"
MAXIMUM = "plugins.alerting.monitor.max_monitors"
DENIED = "opensearch.notifications.core.http.host_deny_list"
COUNTED = "alerting"
EVENTS = "wazuh-events-v5-{}"
FINDINGS = "wazuh-findings-v5-*"
FINDINGS_TITLE = "Findings of the rules that send a message"
APPLICATION, RULE, LEVEL = "service.name", "wazuh.rule.id", "wazuh.rule.level"
HOST, SOURCE = "wazuh.agent.host.hostname", "source.address"
HAPPENED, STORED = "event.start", "@timestamp"
UNKNOWN = "-"
SINCE = {"min": {"field": HAPPENED, "format": "yyyy-MM-dd HH:mm 'UTC'"}}
SEVERITIES = {
    "critical": "1",
    "high": "2",
    "medium": "3",
    "low": "4",
    "informational": "5",
}
EVERYTHING = {"size": 1000, "query": {"match_all": {}}}
BUCKETS = 1000
NOT_YET = (http.client.NOT_FOUND, http.client.SERVICE_UNAVAILABLE)
TRY_AGAIN = 75
BEFORE = "The content Wazuh had before is still in use."
AFTER = "Wazuh uses the new content only in part until a deploy succeeds."


class NotReadyError(Exception):
    """The indexer or its Content Manager is still starting."""


@contextmanager
def telling(state):
    """
    Args:
        state: what Wazuh uses when a step below is refused.
    """
    try:
        yield
    except SystemExit as error:
        raise SystemExit(f"{state} {error}") from error


class Indexer:
    """
    Args:
        settings: the object of the standard input.
    """

    def __init__(self, settings):
        account = f"{settings['username']}:{settings['password']}".encode()
        self.headers = {
            "Authorization": "Basic " + base64.b64encode(account).decode(),
            "Content-Type": "application/json",
        }
        self.address = urllib.parse.urlsplit(settings["url"]).netloc
        self.context = ssl.create_default_context(cafile=settings["ca"])
        self.timeout = settings["timeout"]

    def connect(self):
        return http.client.HTTPSConnection(
            self.address, timeout=self.timeout, context=self.context
        )

    def call(self, method, path, body=None):
        connection = self.connect()
        try:
            connection.request(
                method,
                path,
                body=None if body is None else json.dumps(body),
                headers=self.headers,
            )
            response = connection.getresponse()
            text = response.read().decode()
        except (OSError, http.client.HTTPException) as error:
            raise NotReadyError(f"{method} {path}: {error}") from error
        finally:
            connection.close()
        refused = f"{method} {path} answered HTTP {response.status}: {text}"
        if response.status in NOT_YET:
            raise NotReadyError(refused)
        if response.status not in (http.client.OK, http.client.CREATED):
            raise SystemExit(refused)
        return json.loads(text)


def bare(document):
    """
    Args:
        document: content as the Content Manager keeps it.

    Returns:
        What a role wrote of it.
    """
    return {
        key: bare(value) if key == "metadata" else value
        for key, value in document.items()
        if key not in MADE_BY_THE_MANAGER
    }


def name_of(kind, document):
    return document["name"] if kind == "decoders" else document["metadata"]["title"]


def covers(held, wanted):
    """
    Args:
        held: a part of what the manager holds, with everything it added.
        wanted: the same part as we would send it.

    Returns:
        Whether the manager holds all we want.
    """
    if isinstance(wanted, dict):
        return isinstance(held, dict) and all(
            key in held and covers(held[key], value) for key, value in wanted.items()
        )
    if isinstance(wanted, list):
        return (
            isinstance(held, list)
            and len(held) == len(wanted)
            and all(map(covers, held, wanted))
        )
    return held == wanted


def condition(field, value):
    """
    Args:
        field: a field of an event, with ``|startswith`` for its beginning.
        value: what it holds, a list for one of several values.

    Returns:
        The query as the indexer keeps it.
    """
    name, _, way = field.partition("|")
    if way:
        return {"prefix": {name: {"value": value}}}
    if isinstance(value, list):
        return {"terms": {name: value}}
    return {"term": {name: {"value": value}}}


def between(field, start, end, *, whole=False):
    """
    Args:
        field: a field that holds a time.
        start: the time before the first one, ``None`` for any.
        end: the last time that counts, with ``whole`` the first that does not.

    Returns:
        The query as the indexer keeps it.
    """
    return {
        "range": {
            field: {
                "from": start,
                "to": end,
                "include_lower": start is None,
                "include_upper": not whole,
            }
        }
    }


def or_unknown(field):
    """
    Args:
        field: a field a document may lack.

    Returns:
        Where a group gets its value or :data:`UNKNOWN` from.
    """
    held = f"doc.containsKey('{field}') && doc['{field}'].size() > 0"
    source = f"{held} ? doc['{field}'].value : '{UNKNOWN}'"
    return {"script": {"source": source, "lang": "painless"}}


def key_of(field):
    """
    Args:
        field: a field a monitor counts by.

    Returns:
        Its name in an alert. A dot would make an object of it there, and the
        index of the alerts drops every alert, without an error, once another
        monitor has stored a plain value under the first word.
    """
    return field.replace(".", "_")


class Content:
    """
    Args:
        indexer: an :class:`Indexer`.
        settings: the object of the standard input.
    """

    def __init__(self, indexer, settings):
        self.indexer = indexer
        self.author = settings["author"]
        self.root = settings["root"]
        self.integrations = settings["integrations"]

    def refresh(self, kind):
        self.indexer.call("POST", f"/wazuh-threatintel-{kind}/_refresh")

    def held(self, kind):
        """
        Args:
            kind: one of :data:`KINDS` or ``policies``.

        Returns:
            Per space the documents by their id.
        """
        index = f"/wazuh-threatintel-{kind}"
        self.refresh(kind)
        query = {"size": 1000, "query": {"terms": {"space.name": SPACES}}}
        spaces = {space: {} for space in SPACES}
        for hit in self.indexer.call("POST", f"{index}/_search", query)["hits"]["hits"]:
            document = hit["_source"]["document"]
            spaces[hit["_source"]["space"]["name"]][document["id"]] = document
        return spaces

    def ours(self, kind):
        return {
            space: {
                key: document
                for key, document in documents.items()
                if document["metadata"].get("author") == self.author
            }
            for space, documents in self.held(kind).items()
        }

    def wanted(self, kind):
        """
        Returns:
            ``(integration, document)`` by name, for one of :data:`KINDS`.
        """
        found = {}
        for integration in self.integrations:
            own = [integration] if kind == "integrations" else integration[kind]
            for document in own:
                body = {
                    "enabled": True,
                    **{key: document[key] for key in document if key not in KINDS},
                    "metadata": {
                        **METADATA,
                        "author": self.author,
                        **document["metadata"],
                    },
                }
                found[name_of(kind, body)] = (integration["metadata"]["title"], body)
        return found

    def ids_in(self, space):
        """
        Args:
            space: one of :data:`SPACES`.

        Returns:
            By the title of each of our rules the id a finding names. It belongs
            to the copy the detectors work with, one per space.

        Raises:
            NotReadyError: a rule has no copy yet.
        """
        ours = self.ours("rules")[space]
        hits = self.indexer.call("POST", COPIES, EVERYTHING)["hits"]["hits"]
        copies = {
            hit["_source"].get("document", {}).get("id"): hit["_id"]
            for hit in hits
            if hit["_source"].get("space") == space
        }
        missing = [
            one["metadata"]["title"] for key, one in ours.items() if key not in copies
        ]
        if missing:
            raise NotReadyError(f"no detector can use {', '.join(missing)} yet")
        return {one["metadata"]["title"]: copies[key] for key, one in ours.items()}

    def differs(self, kind, document, held):
        ignored = (*KINDS, "kvdbs") if kind == "integrations" else ()
        kept = {key: held[key] for key in held if key not in ignored}
        return bare(kept) != document

    def rules_in(self, space):
        """
        Args:
            space: one of :data:`SPACES`.

        Returns:
            Per integration of ours the ids of its rules, sorted.
        """
        rules = self.ours("rules")[space]
        return {
            one["metadata"]["title"]: sorted(
                key for key in one.get("rules", ()) if key in rules
            )
            for one in self.ours("integrations")[space].values()
        }

    def up_to_date(self):
        for kind in KINDS:
            wanted = self.wanted(kind)
            for documents in self.ours(kind).values():
                held = {name_of(kind, one): one for one in documents.values()}
                if held.keys() != wanted.keys() or len(held) != len(documents):
                    return False
                if any(
                    self.differs(kind, wanted[name][1], held[name]) for name in held
                ):
                    return False
        ours = self.ours("integrations")
        roots = self.ours("decoders")
        return all(
            set(ours[space]) <= set(policy["integrations"])
            and policy["root_decoder"] in roots[space]
            for space in SPACES
            for policy in [self.policy(space)]
        )

    def policy(self, space):
        """
        Raises:
            NotReadyError: the Content Manager has not set up the space yet.
        """
        for policy in self.held("policies")[space].values():
            return policy
        raise NotReadyError(f"the space {space} has no policy yet")

    def write_root(self):
        root = next(
            key
            for key, one in self.ours("decoders")[DRAFT].items()
            if one["name"] == self.root
        )
        held = bare(self.policy(DRAFT))
        if held["root_decoder"] == root:
            return
        kept = {key: held[key] for key in POLICY}
        metadata = {
            key: held["metadata"].get(key) or usual
            for key, usual in {**POLICY_METADATA, "author": self.author}.items()
        }
        self.indexer.call(
            "PUT",
            f"{MANAGER}/policy/{DRAFT}",
            {"resource": {**kept, "metadata": metadata, "root_decoder": root}},
        )

    def refuse_foreign(self):
        """
        Raises:
            SystemExit: somebody else holds a name or the root decoder we need.
        """
        for kind in KINDS:
            wanted = self.wanted(kind)
            for space, documents in self.held(kind).items():
                for document in documents.values():
                    if (
                        name_of(kind, document) in wanted
                        and document["metadata"].get("author") != self.author
                    ):
                        raise SystemExit(
                            f"{name_of(kind, document)} in the space {space} belongs to "
                            f"{document['metadata'].get('author')!r}: rename it"
                        )
        held, ours = self.held("decoders"), self.ours("decoders")
        for space in SPACES:
            root = self.policy(space)["root_decoder"]
            if root in held[space] and root not in ours[space]:
                raise SystemExit(
                    f"the root decoder of the space {space} is "
                    f"{held[space][root]['name']}: make it a child of {self.root}"
                )

    def write_draft(self):
        """
        Returns:
            The ids of our content before and after, per kind.
        """
        touched = {kind: set().union(*self.ours(kind).values()) for kind in KINDS}
        for kind in KINDS:
            held = {name_of(kind, one): one for one in self.ours(kind)[DRAFT].values()}
            parents = {
                one["metadata"]["title"]: key
                for key, one in self.ours("integrations")[DRAFT].items()
            }
            for name, (integration, document) in self.wanted(kind).items():
                path = f"{MANAGER}/{kind}"
                if name not in held:
                    body = {"resource": document}
                    if kind != "integrations":
                        body["integration"] = parents[integration]
                    self.indexer.call("POST", path, body)
                elif self.differs(kind, document, held[name]):
                    body = dict(document)
                    if kind == "integrations":
                        body |= {
                            key: held[name][key]
                            for key in ("rules", "decoders", "kvdbs")
                        }
                    self.indexer.call(
                        "PUT", f"{path}/{held[name]['id']}", {"resource": body}
                    )
        return {kind: touched[kind] | set(self.ours(kind)[DRAFT]) for kind in KINDS}

    def remove_stale(self):
        for kind in reversed(KINDS):
            wanted = self.wanted(kind)
            for key, document in self.ours(kind)[DRAFT].items():
                if name_of(kind, document) not in wanted:
                    self.indexer.call("DELETE", f"{MANAGER}/{kind}/{key}")

    def promote(self, source, target, ours):
        """
        Args:
            source: the space the content leaves.
            target: the space it goes to.
            ours: the ids that may move, per kind.

        Raises:
            SystemExit: a change of another author would have to move too,
                because the policy with its list of integrations moves as a
                whole.
        """
        policies = [self.policy(space) for space in (source, target)]
        changed = [
            field
            for field in POLICY
            if field not in WRITTEN_BY_US
            and policies[0].get(field) != policies[1].get(field)
        ]
        if changed:
            raise SystemExit(
                f"the policies of the spaces {source} and {target} differ in "
                f"{', '.join(changed)}: promote or take back that change, "
                "then deploy again"
            )
        spaces = self.held("integrations")
        known = {**spaces[target], **spaces[source]}
        listed = [set(policy["integrations"]) for policy in policies]
        foreign = (listed[0] ^ listed[1]) - ours["integrations"]
        if foreign:
            names = sorted(known[key]["metadata"]["title"] for key in foreign)
            raise SystemExit(
                f"the spaces {source} and {target} differ in {', '.join(names)} of "
                "another author: promote or take back that change, then deploy again"
            )
        self.refresh("*")
        path = f"{MANAGER}/promote"
        changes = self.indexer.call("GET", f"{path}?space={source}")["changes"]
        moving = {
            kind: [entry for entry in entries if entry["id"] in ours.get(kind, ())]
            for kind, entries in changes.items()
        }
        moving["policy"] = changes["policy"]
        if any(moving.values()):
            self.indexer.call("POST", path, {"space": source, "changes": moving})

    def readers(self):
        """
        Returns:
            The ids of our integrations in the space test by their title.
        """
        return {
            one["metadata"]["title"]: key
            for key, one in self.ours("integrations")[TEST].items()
        }

    def look(self, line, reader):
        """
        Args:
            line: an event as the agent sends it.
            reader: the id of the integration in the space test that reads it.

        Returns:
            The ``fields`` the decoders write, the ``errors`` of an event the
            index would refuse and the titles of the ``rules`` that find it.

        Raises:
            NotReadyError: the Engine is still loading the space.
        """
        message = self.indexer.call(
            "POST",
            f"{MANAGER}/logtest",
            {
                "space": TEST,
                "integration": reader,
                "queue": 1,
                "location": "journald",
                "event": json.dumps(line),
                "trace_level": "NONE",
            },
        )["message"]
        answer = message["normalization"]
        if "validation" not in answer:
            raise NotReadyError(answer["error"])
        valid = answer["validation"]
        return {
            "fields": answer["output"],
            "errors": [] if valid["valid"] else valid["errors"],
            "rules": sorted(
                {
                    match["rule"]["title"]
                    for match in message["detection"].get("matches", ())
                }
            ),
        }

    @staticmethod
    def compare(sample, seen):
        """
        Args:
            sample: an entry of ``samples``: its ``name``, the ``fields`` the
                decoders have to write and the titles of the ``rules`` that have
                to find its line, no other one.
            seen: what :meth:`look` returned for the line.

        Returns:
            One line per difference.
        """
        name = sample["name"]
        wrong = [f"{name}: {error}" for error in seen["errors"]]
        for field, expected in sample["fields"].items():
            value = seen["fields"]
            for part in field.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if value != expected:
                wrong.append(f"{name}: {field} is {value!r}, not {expected!r}")
        expected = sorted(sample.get("rules", ()))
        if seen["rules"] != expected:
            wrong.append(f"{name}: finds {seen['rules']}, not {expected}")
        return wrong

    def read_samples(self):
        """
        Raises:
            NotReadyError: the Engine is still loading the space.
            SystemExit: a sample is read differently, every one is named.
        """
        readers = self.readers()
        wrong = [
            error
            for integration in self.integrations
            for sample in integration["samples"]
            for error in self.compare(
                sample,
                self.look(sample["line"], readers[integration["metadata"]["title"]]),
            )
        ]
        if wrong:
            raise SystemExit("\n".join(wrong))


class Channels:
    """
    Args:
        indexer: an :class:`Indexer`.
        settings: the object of the standard input.
    """

    def __init__(self, indexer, settings):
        self.indexer = indexer
        self.mark = f"{settings['author']}: "
        self.denied = settings["messages"]["denied"]
        self.wanted = {
            key: {**config, "description": self.mark + config["description"]}
            for key, config in settings["messages"]["channels"].items()
        }

    def held(self):
        """
        Returns:
            Our channels by their id.
        """
        listed = self.indexer.call("GET", f"{CHANNELS}?from_index=0&max_items=1000")
        return {
            one["config_id"]: one["config"]
            for one in listed["config_list"]
            if one["config"].get("description", "").startswith(self.mark)
        }

    def guarded(self):
        """
        Returns:
            Whether a webhook is refused every address it may not reach.
        """
        held = self.indexer.call("GET", f"{SETTINGS}?flat_settings=true")
        return held["persistent"].get(DENIED) == self.denied

    def up_to_date(self):
        held = self.held()
        return (
            self.guarded()
            and held.keys() == self.wanted.keys()
            and all(covers(held[key], self.wanted[key]) for key in held)
        )

    def open(self):
        if not self.guarded():
            self.indexer.call("PUT", SETTINGS, {"persistent": {DENIED: self.denied}})
        held = self.held()
        for key, config in self.wanted.items():
            if key not in held:
                self.indexer.call(
                    "POST", CHANNELS, {"config_id": key, "config": config}
                )
            elif not covers(held[key], config):
                self.indexer.call("PUT", f"{CHANNELS}/{key}", {"config": config})

    def close(self):
        """Take away what no message uses any more, a server after its channel."""
        held = self.held()
        for key in sorted(
            held.keys() - self.wanted.keys(),
            key=lambda one: held[one]["config_type"] == MAIL_SERVER,
        ):
            self.indexer.call("DELETE", f"{CHANNELS}/{key}")


class Detection:
    """
    Args:
        indexer: an :class:`Indexer`.
        settings: the object of the standard input.
    """

    def __init__(self, indexer, settings):
        self.indexer = indexer
        self.mark = f"{settings['author']}: "
        self.minutes = settings["minutes"]
        self.maximum = settings["maximum"]
        self.integrations = settings["integrations"]
        self.messages = settings["messages"]

    def found(self, path):
        """
        Args:
            path: :data:`DETECTORS` or :data:`MONITORS`.

        Returns:
            Id and body of everything it holds.
        """
        hits = self.indexer.call("POST", f"{path}/_search", EVERYTHING)["hits"]["hits"]
        kind = path.rpartition("/")[2].removesuffix("s")
        return [(hit["_id"], hit["_source"].get(kind, hit["_source"])) for hit in hits]

    def detectors(self):
        """
        Returns:
            ``(id, body)`` of our detectors by the title of their integration.
        """
        return {
            one["name"]: (key, one)
            for key, one in self.found(DETECTORS)
            if self.source(one).get("description", "").startswith(self.mark)
        }

    @staticmethod
    def source(detector):
        return detector["inputs"][0]["detector_input"]

    def monitors(self):
        """
        Returns:
            ``(id, body)`` of our monitors by their name.
        """
        return {
            one["name"]: (key, one)
            for key, one in self.found(MONITORS)
            if one.get("name", "").startswith(self.mark)
        }

    def room(self):
        """
        Returns:
            How many monitors the manager has to hold: ours at most and every
            one of somebody else. Each detector has a monitor of its own, which
            the manager does not count.
        """
        counted = [
            one for _, one in self.found(MONITORS) if one.get("owner") == COUNTED
        ]
        return self.maximum + len(counted) - len(self.monitors())

    def schedule(self):
        return {"period": {"interval": self.minutes, "unit": "MINUTES"}}

    def detector(self, integration, rules):
        """
        Args:
            integration: an entry of ``integrations``.
            rules: the ids of its rules.

        Returns:
            The body of its detector.
        """
        title = integration["metadata"]["title"]
        return {
            "name": title,
            "enabled": True,
            "detector_type": title,
            "schedule": self.schedule(),
            "inputs": [
                {
                    "detector_input": {
                        "description": self.mark
                        + integration["metadata"]["description"],
                        "indices": [EVENTS.format(integration["category"])],
                        "custom_rules": [{"id": rule} for rule in rules],
                        "pre_packaged_rules": [],
                    }
                }
            ],
            "triggers": [],
        }

    def monitor(self, integration, entry):
        """
        Args:
            integration: an entry of ``integrations``.
            entry: one of its ``monitors``.

        Returns:
            The body of the monitor. It raises one alert per combination of the
            fields ``per`` that has ``count`` events within ``minutes``, by the
            time they happened. The window ends one round ago, so a line that
            takes a moment to arrive still counts. The manager stores it in this
            form only, whatever it is given.
        """
        told = self.messages["counted"].get(entry["title"], {})
        rows = self.tellers(entry["per"][-1], entry["count"])
        return self.counting(
            entry["title"],
            EVENTS.format(integration["category"]),
            severity=entry["severity"],
            count=entry["count"],
            chosen=[
                self.window(HAPPENED, entry["minutes"], self.minutes),
                *(condition(*part) for part in entry["where"].items()),
            ],
            settled=self.window(HAPPENED, entry["minutes"], 2 * self.minutes),
            excepted=[self.exception(one) for one in told.get("excepted", ())],
            groups={field: {"field": field} for field in entry["per"]},
            said=self.said({"all": {"match_all": {}}}, rows),
            actions=told.get("actions", []),
        )

    def findings(self, ids):
        """
        Args:
            ids: the ids of our rules by their title.

        Returns:
            The body of the monitor that tells what the rules found. It raises
            one alert per rule, application and host, so an analyst who
            acknowledges one silences no other.
        """
        told = self.messages["findings"]
        ours = {key: ids[title] for key, title in told["rules"].items()}
        known = {"terms": {RULE: sorted(ours.values())}}
        parts = {
            **{key: condition(RULE, rule) for key, rule in ours.items()},
            **{
                key: {
                    "bool": {"filter": [condition(LEVEL, level)], "must_not": [known]}
                }
                for key, level in told["others"].items()
            },
        }
        levels = list(told["others"].values())
        return self.counting(
            FINDINGS_TITLE,
            FINDINGS,
            severity=levels[0],
            count=1,
            chosen=[self.window(STORED, told["minutes"]), condition(LEVEL, levels)],
            settled=self.window(STORED, told["minutes"], self.minutes),
            excepted=[
                self.exception(one, condition(RULE, ids[title]))
                for title, listed in told["excepted"].items()
                for one in listed
            ],
            groups={
                RULE: {"field": RULE},
                APPLICATION: or_unknown(APPLICATION),
                HOST: or_unknown(HOST),
            },
            said=self.said(parts, self.finders()),
            actions=told["actions"],
        )

    @staticmethod
    def window(field, minutes, ago=0):
        """
        Args:
            field: a field that holds a time.
            minutes: how long the window is.
            ago: how many minutes ago it ends.

        Returns:
            The query for it.
        """
        end = "{{period_end}}||-"
        found = between(field, f"{end}{ago + minutes}m", f"{end}{ago}m")
        found["range"][field]["format"] = "epoch_millis"
        return found

    @staticmethod
    def exception(one, *more):
        """
        Args:
            one: ``application`` and the day ``before`` which it sends nothing.
            more: further conditions.

        Returns:
            The query for what an exception of the inventory leaves out. It ends
            by itself, without a deploy.
        """
        time = between(HAPPENED, None, one["before"], whole=True)
        return {
            "bool": {
                "filter": [*more, condition(APPLICATION, one["application"]), time]
            }
        }

    @staticmethod
    def said(parts, rows):
        """
        Args:
            parts: the queries a message has a text for, by their name.
            rows: what :meth:`tellers` or :meth:`finders` returned.

        Returns:
            The aggregation the actions read. The groups that raise the alerts
            come in pages, and an action only gets the last one, which is empty.
        """
        return {"filters": {"filters": parts}, "aggregations": {"who": rows}}

    def named(self, field, **more):
        """
        Args:
            field: a field a message names the most frequent values of.
            more: further settings of the aggregation.

        Returns:
            The aggregation for them.
        """
        return {"terms": {"field": field, "size": self.messages["named"], **more}}

    def tellers(self, counted, least):
        """
        Args:
            counted: the field whose values a monitor counts by.
            least: how many lines one of these values needs.

        Returns:
            One row per application with such a value. It counts the lines of
            these values alone, on whatever host they were written.
        """
        many = {"field": counted, "min_doc_count": least}
        return {
            "terms": {"field": APPLICATION, "size": BUCKETS},
            "aggregations": {
                "since": SINCE,
                "hosts": self.named(HOST, missing=UNKNOWN),
                "source": self.named(counted, min_doc_count=least),
                "many": {"terms": {**many, "size": BUCKETS}},
                "total": {
                    "sum_bucket": {"buckets_path": ["many._count"], "format": "0"}
                },
                "enough": {
                    "bucket_selector": {
                        "buckets_path": {"values": "many._bucket_count"},
                        "script": {"source": "params.values > 0", "lang": "painless"},
                    }
                },
            },
        }

    def finders(self):
        """
        Returns:
            One row per application, host and rule with a finding.
        """
        fields = [
            {"field": field, "missing": UNKNOWN} for field in (APPLICATION, HOST, RULE)
        ]
        return {
            "multi_terms": {"size": BUCKETS, "terms": fields},
            "aggregations": {
                "since": SINCE,
                "source": self.named(SOURCE, missing=UNKNOWN),
            },
        }

    def counting(
        self,
        title,
        index,
        *,
        severity,
        count,
        chosen,
        settled,
        excepted,
        groups,
        said,
        actions,
    ):
        """
        Args:
            title: what the monitor is called.
            index: where it looks.
            severity: a key of :data:`SEVERITIES`.
            count: how many documents of one group raise an alert.
            chosen: the queries a document has to meet.
            settled: the query for the ones older than a round. They alone
                raise an alert when nothing collects equal messages, so the
                first message knows what happened in the same minute.
            excepted: the queries it must not meet.
            groups: per field where its value comes from.
            said: what :meth:`said` returned.
            actions: what the monitor does with its alerts.

        Returns:
            The body of a monitor.
        """
        title = self.mark + title
        waits = self.messages["waits"]
        query = {
            "size": 0,
            "query": {
                "bool": {
                    "filter": chosen,
                    **({"must_not": excepted} if excepted else {}),
                }
            },
            "aggregations": {
                "group": {
                    "composite": {
                        "size": BUCKETS,
                        "sources": [
                            {key_of(field): {"terms": place}}
                            for field, place in groups.items()
                        ],
                    },
                    **(
                        {"aggregations": {"settled": {"filter": settled}}}
                        if waits
                        else {}
                    ),
                },
                **({"said": said} if actions else {}),
            },
        }
        return {
            "type": "monitor",
            "name": title,
            "monitor_type": "bucket_level_monitor",
            "enabled": True,
            "schedule": self.schedule(),
            "inputs": [
                {
                    "search": {
                        "indices": [index],
                        "query": query,
                    }
                }
            ],
            "triggers": [
                {
                    "bucket_level_trigger": {
                        "name": title,
                        "severity": SEVERITIES[severity],
                        "condition": {
                            "buckets_path": {
                                "count": "settled._count" if waits else "_count"
                            },
                            "parent_bucket_path": "group",
                            "script": {
                                "source": f"params.count >= {count}",
                                "lang": "painless",
                            },
                        },
                        "actions": actions,
                    }
                }
            ],
        }

    def wanted(self, rules, ids):
        """
        Args:
            rules: per integration the ids of its rules.
            ids: the ids of our rules by their title.

        Returns:
            The detectors and the monitors by name.
        """
        detectors = {
            one["metadata"]["title"]: self.detector(one, found)
            for one in self.integrations
            for found in [rules.get(one["metadata"]["title"])]
            if found
        }
        monitors = [
            self.monitor(one, entry)
            for one in self.integrations
            for entry in one["monitors"]
        ]
        if self.messages["findings"]:
            monitors.append(self.findings(ids))
        return detectors, {one["name"]: one for one in monitors}

    def allowed(self):
        held = self.indexer.call("GET", f"{SETTINGS}?flat_settings=true")
        return int(held["persistent"].get(MAXIMUM, 0)) >= self.room()

    def up_to_date(self, rules, ids):
        return self.allowed() and all(
            held.keys() == wanted.keys()
            and all(covers(held[name][1], wanted[name]) for name in wanted)
            for held, wanted in zip(
                (self.detectors(), self.monitors()),
                self.wanted(rules, ids),
                strict=True,
            )
        )

    def let_go(self, rules):
        """
        Args:
            rules: per integration the ids of the rules that stay.

        A rule only leaves the manager when no detector uses it any more.
        """
        for title, (key, held) in self.detectors().items():
            source = self.source(held)
            stay = [
                one
                for one in source["custom_rules"]
                if one["id"] in rules.get(title, ())
            ]
            if not stay:
                self.indexer.call("DELETE", f"{DETECTORS}/{key}")
            elif stay != source["custom_rules"]:
                source["custom_rules"] = stay
                self.indexer.call("PUT", f"{DETECTORS}/{key}", held)

    def bring(self, path, held, wanted):
        """
        Args:
            path: :data:`DETECTORS` or :data:`MONITORS`.
            held: ``(id, body)`` by name.
            wanted: the bodies by name.
        """
        for name in held.keys() - wanted.keys():
            self.indexer.call("DELETE", f"{path}/{held[name][0]}")
        for name, body in wanted.items():
            if name not in held:
                self.indexer.call("POST", path, body)
            elif not covers(held[name][1], body):
                self.indexer.call("PUT", f"{path}/{held[name][0]}", body)

    def publish(self, rules, ids):
        """
        Args:
            rules: per integration the ids of its rules.
            ids: the ids of our rules by their title.
        """
        if not self.allowed():
            self.indexer.call("PUT", SETTINGS, {"persistent": {MAXIMUM: self.room()}})
        detectors, monitors = self.wanted(rules, ids)
        self.bring(DETECTORS, self.detectors(), detectors)
        self.bring(MONITORS, self.monitors(), monitors)


def up_to_date(content, detection, channels):
    return (
        content.up_to_date()
        and channels.up_to_date()
        and detection.up_to_date(content.rules_in(CUSTOM), content.ids_in(CUSTOM))
    )


def publish(content, detection, channels):
    with telling(BEFORE):
        ours = content.write_draft()
        content.write_root()
        content.remove_stale()
        content.promote(DRAFT, TEST, ours)
        content.read_samples()
    with telling(AFTER):
        detection.let_go(content.rules_in(TEST))
        content.promote(TEST, CUSTOM, ours)
        channels.open()
        detection.publish(content.rules_in(CUSTOM), content.ids_in(CUSTOM))
        channels.close()


def main():
    settings = json.load(sys.stdin)
    indexer = Indexer(settings)
    content = Content(indexer, settings)
    watching = Detection(indexer, settings), Channels(indexer, settings)
    try:
        with telling(BEFORE):
            content.refuse_foreign()
        if up_to_date(content, *watching):
            print("OK")
            return 0
        publish(content, *watching)
        if not up_to_date(content, *watching):
            raise SystemExit(
                f"{AFTER} The Content Manager holds other content than it was given"
            )
    except NotReadyError as error:
        print(error, file=sys.stderr)
        return TRY_AGAIN
    print("CHANGED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
