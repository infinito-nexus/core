# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import copy
import json
import re
import unittest

import jinja2
from ansible.errors import AnsibleFilterError

from plugins.action.cloudflare_records_converged import converged, expected
from plugins.filter import knot_delegation as delegation
from plugins.filter.domain_tools import to_zone
from tests.utils.cloudflare_apply import (
    applying_tasks,
    module_rejections,
    role_tasks,
    solo_for_every_state,
)
from tests.utils.knot_keys import (
    ALGORITHM,
    FIRST_KSK,
    HOSTS,
    HOUR,
    NEW_ZONE_KSK,
    NOW,
    OLD_KSK,
    OWNER,
    PARENT,
    ROLLED_KSK,
    SECOND_KSK,
    ZONE,
    ZSK,
    active,
    addresses,
    build,
    cloudflare_zones,
    digest,
    ds_output,
    ds_record,
    hostvars,
    ipv6_addresses,
)
from tests.utils.templating import render_binds
from utils.cache.files import PROJECT_ROOT, read_text

KNOT_DIR = PROJECT_ROOT / "roles" / "svc-dns-knot" / "templates"
ZONE_TEMPLATE = read_text(str(KNOT_DIR / "zone.j2"))
LISTEN = re.compile(r"^  listen: \[ (.+) \]$", re.MULTILINE)
STAGING = "staging.example.org"
STAGING_ZONE = f"ws.{STAGING}"
CO_UK = "example.co.uk"
CO_UK_ZONE = f"ws.{CO_UK}"
NO_READY_KEY = "error: (no key ready for submission)"


def answers(zone, zones):
    return {
        candidate: cloudflare_zones(candidate, zones)
        for candidate in delegation.knot_parent_candidates(zone)
    }


def zone_file(template, ip4s, ip6s):
    """Args:
        template: the text of ``templates/zone.j2`` of ``svc-dns-knot``.
        ip4s: ``KNOT_ADDRESSES``, the primary first.
        ip6s: ``KNOT_ADDRESSES_V6`` of the same hosts.

    Returns:
        ``(targets, a, aaaa)``: the absolute NS targets, and ``{target:
        address}`` of the A and the AAAA records of the zone file.
    """
    environment = jinja2.Environment(
        trim_blocks=True,
        undefined=jinja2.StrictUndefined,
        autoescape=jinja2.select_autoescape(default_for_string=False),
    )
    text = environment.from_string(template).render(
        KNOT_ZONE=ZONE,
        KNOT_ADDRESSES=list(ip4s),
        KNOT_ADDRESSES_V6=ip6s,
        application_id="svc-dns-knot",
    )
    targets, a, aaaa = [], {}, {}
    for fields in (line.split() for line in text.splitlines()):
        if fields[1:2] == ["NS"]:
            targets.append(f"{fields[2]}.{ZONE}")
        elif fields[1:2] == ["A"]:
            a[f"{fields[0]}.{ZONE}"] = fields[2]
        elif fields[1:2] == ["AAAA"]:
            aaaa[f"{fields[0]}.{ZONE}"] = fields[2]
    return targets, a, aaaa


def listeners(dual_stack):
    """Args:
        dual_stack: whether the network of ``svc-dns-knot`` is dual-stack.

    Returns:
        The addresses ``templates/knot.conf.j2`` makes the server listen on.
    """
    conf = render_binds("svc-dns-knot", "knot.conf.j2", dual_stack)
    (listen,) = LISTEN.findall(conf)
    return listen.split(", ")


def delegation_findings(records, template, dual_stack=False):
    """Args:
        records: the ``cloudflare_records`` entries of a delegation of
            ``HOSTS``.
        template: the text of ``templates/zone.j2``.
        dual_stack: whether every host runs ``standard``.

    Returns:
        One message per gap: NS targets, glue A or glue AAAA other than the
        zone file's, an AAAA in the glue or the zone file while knot listens
        on IPv4 only, a record outside the parent zone, and not exactly one
        DS of the subzone.
    """
    findings = []
    targets, zone_a, zone_aaaa = zone_file(
        template, addresses(HOSTS).values(), ipv6_addresses(HOSTS, dual_stack)
    )
    ns = [r["value"] for r in records if r["type"] == "NS" and r["name"] == ZONE]
    if ns != targets:
        findings.append(f"NS {ns} differ from the zone file {targets}")
    a = {r["name"]: r["content"] for r in records if r["type"] == "A"}
    if a != zone_a:
        findings.append(f"glue A {a} differs from the zone file {zone_a}")
    aaaa = {
        r["name"]: r["content"]
        for r in records
        if r["type"] == "AAAA" and r.get("state") != "absent"
    }
    if aaaa != zone_aaaa:
        findings.append(f"glue AAAA {aaaa} differs from the zone file {zone_aaaa}")
    if "::@53" not in listeners(dual_stack) and (aaaa or zone_aaaa):
        findings.append(
            f"AAAA glue {sorted(aaaa)} and zone file AAAA {sorted(zone_aaaa)} "
            f"while knot listens on IPv4 only"
        )
    outside = sorted({r["zone"] for r in records} - {PARENT})
    if outside:
        findings.append(f"records outside {PARENT}: {outside}")
    if [r["name"] for r in records if r["type"] == "DS"] != [ZONE]:
        findings.append("not exactly one DS of the subzone")
    return findings


def module_findings(records):
    """Args:
        records: the ``cloudflare_records`` entries of a delegation.

    Returns:
        Every argument check of ``community.general.cloudflare_dns`` a record
        fails, rendered through ``tasks/apply.yml`` of
        ``sys-dns-cloudflare-records`` with its solo guard and without it.
    """
    variants = {
        "apply": role_tasks("apply.yml"),
        "unguarded": solo_for_every_state(),
    }
    return [
        f"{variant}: {item['type']} {item['name']}: {message}"
        for variant, tasks in variants.items()
        for item, _, arguments in applying_tasks(tasks, records)
        for message in module_rejections(arguments)
    ]


def cloudflare_rr(record):
    """Args:
        record: a present entry of the delegation.

    Returns:
        The record as the Cloudflare API returns it once it stands, a DS
        with its digest in lowercase.
    """
    rr = {
        "id": f"{record['type']}-{record['name']}",
        "type": record["type"],
        "name": record["name"],
        "ttl": 1,
        "proxied": False,
        "comment": None,
        "tags": [],
    }
    if record["type"] == "DS":
        data = {
            "key_tag": record["key_tag"],
            "algorithm": record["algorithm"],
            "digest_type": record["hash_type"],
            "digest": record["value"].lower(),
        }
        return {**rr, "data": data, "content": " ".join(map(str, data.values()))}
    field = "content" if record["type"] in ("A", "AAAA") else "value"
    return {**rr, "content": record[field]}


def knotc(rc, stdout, stderr):
    return {"rc": rc, "stdout": stdout, "stderr": stderr}


class TestKnotKsk(unittest.TestCase):
    def test_a_new_zone_waits_for_the_submission_of_its_only_ksk(self):
        ksk = delegation.knot_ksk(OWNER, json.dumps([ZSK, NEW_ZONE_KSK]), NOW)
        self.assertEqual(
            ksk, {"tag": FIRST_KSK, "algorithm": ALGORITHM, "submitted": False}
        )

    def test_an_active_ksk_is_submitted(self):
        ksk = delegation.knot_ksk(ZONE, [ZSK, OLD_KSK], NOW)
        self.assertEqual(ksk["tag"], FIRST_KSK)
        self.assertTrue(ksk["submitted"])

    def test_a_rollover_picks_the_new_ksk_until_it_is_submitted(self):
        ksk = delegation.knot_ksk(ZONE, [ZSK, OLD_KSK, ROLLED_KSK], NOW)
        self.assertEqual((ksk["tag"], ksk["submitted"]), (SECOND_KSK, False))

    def test_a_ksk_not_yet_ready_keeps_the_active_ksk(self):
        published = {**ROLLED_KSK, "ready": NOW + HOUR}
        ksk = delegation.knot_ksk(ZONE, [ZSK, OLD_KSK, published], NOW)
        self.assertEqual((ksk["tag"], ksk["submitted"]), (FIRST_KSK, True))

    def test_a_retiring_ksk_is_never_current(self):
        retiring = {**OLD_KSK, "retire-active": NOW - 60}
        active_ksk = {**ROLLED_KSK, "active": NOW - 60}
        ksk = delegation.knot_ksk(ZONE, [ZSK, retiring, active_ksk], NOW)
        self.assertEqual((ksk["tag"], ksk["submitted"]), (SECOND_KSK, True))
        with self.assertRaisesRegex(AnsibleFilterError, "no ready, unretired KSK"):
            delegation.knot_ksk(ZONE, [ZSK, retiring], NOW)

    def test_negative_control_timers_of_another_format_fail(self):
        human = {**NEW_ZONE_KSK, "ready": "-1h"}
        with self.assertRaisesRegex(AnsibleFilterError, "no integer 'ready'"):
            delegation.knot_ksk(ZONE, [ZSK, human], NOW)


class TestKnotDs(unittest.TestCase):
    def setUp(self):
        self.ksk = delegation.knot_ksk(ZONE, [ZSK, NEW_ZONE_KSK], NOW)

    def test_the_ds_is_the_sha256_ds_of_the_current_ksk(self):
        record = delegation.knot_ds(
            OWNER, self.ksk, ds_output(OWNER, FIRST_KSK, SECOND_KSK)
        )
        self.assertEqual(
            record,
            {
                "key_tag": FIRST_KSK,
                "algorithm": ALGORITHM,
                "hash_type": 2,
                "value": digest(FIRST_KSK, 2).upper(),
            },
        )

    def test_negative_control_a_ds_of_another_key_fails(self):
        with self.assertRaisesRegex(
            AnsibleFilterError, rf"current KSK {FIRST_KSK}.*\[{SECOND_KSK}\]"
        ):
            delegation.knot_ds(ZONE, self.ksk, ds_output(OWNER, SECOND_KSK))

    def test_negative_control_a_ds_without_sha256_fails(self):
        sha384 = "".join(
            line
            for line in ds_output(OWNER, FIRST_KSK).splitlines(keepends=True)
            if f" {ALGORITHM} 4 " in line
        )
        with self.assertRaisesRegex(AnsibleFilterError, "names 0 SHA-256 DS"):
            delegation.knot_ds(ZONE, self.ksk, sha384)

    def test_negative_control_a_ds_of_another_zone_fails(self):
        with self.assertRaisesRegex(AnsibleFilterError, "a DS of other.example.org"):
            delegation.knot_ds(
                ZONE, self.ksk, ds_output("other.example.org.", FIRST_KSK)
            )


class TestKnotParentZone(unittest.TestCase):
    def test_the_candidates_are_the_proper_suffixes_longest_first(self):
        self.assertEqual(
            delegation.knot_parent_candidates(CO_UK_ZONE), [CO_UK, "co.uk"]
        )
        self.assertEqual(
            delegation.knot_parent_candidates(f"{STAGING_ZONE}."), [STAGING, PARENT]
        )

    def test_the_parent_is_the_longest_active_cloudflare_zone_above_the_subzone(self):
        cases = {
            ZONE: (active(PARENT, "example.net"), PARENT),
            STAGING_ZONE: (active(PARENT, STAGING), STAGING),
            CO_UK_ZONE: (active(CO_UK), CO_UK),
        }
        for zone, (zones, parent) in cases.items():
            with self.subTest(zone=zone):
                self.assertEqual(
                    delegation.knot_parent_zone(zone, answers(zone, zones)), parent
                )

    def test_negative_control_the_last_two_labels_miss_the_parent(self):
        self.assertEqual(to_zone(CO_UK_ZONE), "co.uk")
        self.assertEqual(to_zone(STAGING_ZONE), PARENT)

    def test_a_name_with_only_a_pending_or_moved_zone_is_no_parent(self):
        for status in ("pending", "moved"):
            with self.subTest(status=status):
                found = answers(STAGING_ZONE, ((STAGING, status), *active(PARENT)))
                self.assertEqual(
                    delegation.knot_parent_zone(STAGING_ZONE, found), PARENT
                )

    def test_negative_control_the_same_zone_active_is_the_parent(self):
        found = answers(STAGING_ZONE, active(STAGING, PARENT))
        self.assertEqual(delegation.knot_parent_zone(STAGING_ZONE, found), STAGING)

    def test_a_missing_or_ambiguous_parent_fails(self):
        cases = {
            "reads no active zone": answers(STAGING_ZONE, active("example.net")),
            "no active zone of": answers(
                STAGING_ZONE, ((STAGING, "pending"), (PARENT, "moved"))
            ),
            "is ambiguous": answers(STAGING_ZONE, active(STAGING, STAGING, PARENT)),
            r"\['active', 'moved'\].*ambiguous": answers(
                STAGING_ZONE, ((STAGING, "moved"), *active(STAGING, PARENT))
            ),
            f"no Cloudflare answer for {STAGING}": {PARENT: active(PARENT)},
        }
        for message, found in cases.items():
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(AnsibleFilterError, message),
            ):
                delegation.knot_parent_zone(STAGING_ZONE, found)


class TestKnotDelegation(unittest.TestCase):
    def test_every_knot_host_gets_its_ns_and_glue_as_in_the_zone_file(self):
        records = build(HOSTS)
        self.assertEqual(delegation_findings(records, ZONE_TEMPLATE), [])
        self.assertEqual(
            [r["type"] for r in records], ["NS", "A", "AAAA"] * len(HOSTS) + ["DS"]
        )
        (ds,) = (r for r in records if r["type"] == "DS")
        self.assertEqual(
            ds,
            {
                "zone": PARENT,
                "type": "DS",
                "name": ZONE,
                "key_tag": FIRST_KSK,
                "algorithm": ALGORITHM,
                "hash_type": 2,
                "value": digest(FIRST_KSK, 2).upper(),
                "solo": True,
            },
        )

    def test_the_glue_and_the_zone_file_carry_the_ipv6_address_of_every_host(self):
        records = build(HOSTS, dual_stack=True)
        self.assertEqual(delegation_findings(records, ZONE_TEMPLATE, True), [])
        self.assertEqual(
            {r["name"]: r["content"] for r in records if r["type"] == "AAAA"},
            {
                f"ns{index}.{ZONE}": internet["ip6"]
                for index, internet in enumerate(HOSTS.values(), start=1)
            },
        )

    def test_legacy_withdraws_the_glue_aaaa_of_every_host(self):
        glue = [r for r in build(HOSTS) if r["type"] == "AAAA"]
        self.assertEqual(
            glue,
            [
                {
                    "zone": PARENT,
                    "type": "AAAA",
                    "name": f"ns{index}.{ZONE}",
                    "state": "absent",
                }
                for index in range(1, len(HOSTS) + 1)
            ],
        )

    def test_only_a_standard_host_with_a_global_address_gets_an_aaaa(self):
        primary, legacy, unset = HOSTS
        facts = hostvars(HOSTS, True)
        facts[legacy]["NETWORK_IP_FAMILIES"] = ["ipv4"]
        for address in ("", "::1", "fd53:73a7:1db0::10", "2001:db8::3"):
            facts[unset]["networks"] = {"internet": {"ip6": address}}
            with self.subTest(address=address):
                self.assertEqual(
                    delegation.knot_ipv6_addresses(HOSTS, facts, True),
                    [HOSTS[primary]["ip6"], "", ""],
                )

    def test_a_network_without_ipv6_publishes_no_aaaa(self):
        self.assertEqual(
            delegation.knot_ipv6_addresses(HOSTS, hostvars(HOSTS, True), False),
            ["", "", ""],
        )

    def test_the_aaaa_carries_the_compressed_address(self):
        facts = hostvars({"knot": {"ip6": "2A01:04F8:0:0::1"}}, True)
        self.assertEqual(
            delegation.knot_ipv6_addresses(["knot"], facts, True), ["2a01:4f8::1"]
        )

    def test_the_server_listens_on_the_families_of_its_network(self):
        self.assertEqual(listeners(False), ["0.0.0.0@53"])
        self.assertEqual(listeners(True), ["0.0.0.0@53", "::@53"])

    def test_negative_control_the_r3_aaaa_glue_and_zone_file_are_found(self):
        r3_glue = {
            "zone": PARENT,
            "type": "AAAA",
            "name": f"ns1.{ZONE}",
            "content": HOSTS["knot-primary"]["ip6"],
            "proxied": False,
            "state": "present",
            "solo": True,
        }
        r3_zone = ZONE_TEMPLATE.replace(
            "{% endfor %}", "ns{{ loop.index }} AAAA 2001:db8::1\n{% endfor %}"
        )
        self.assertNotEqual(r3_zone, ZONE_TEMPLATE)
        plants = {
            "glue": ([*build(HOSTS), r3_glue], ZONE_TEMPLATE),
            "zone file": (build(HOSTS), r3_zone),
        }
        for case, (records, template) in plants.items():
            with self.subTest(case=case):
                findings = delegation_findings(records, template)
                self.assertIn("listens on IPv4 only", " ".join(findings))

    def test_every_record_passes_the_argument_checks_of_cloudflare_dns(self):
        for dual_stack in (False, True):
            with self.subTest(dual_stack=dual_stack):
                self.assertEqual(module_findings(build(HOSTS, dual_stack)), [])

    def test_negative_control_a_secondary_without_an_address_fails(self):
        for address in ("", "127.0.0.1", "2001:db8::2"):
            with self.subTest(address=address):
                hosts = copy.deepcopy(HOSTS)
                hosts["knot-secondary-b"]["ip4"] = address
                with self.assertRaisesRegex(AnsibleFilterError, "knot-secondary-b"):
                    build(hosts)

    def test_the_zone_file_keeps_a_loopback_address_the_glue_refuses(self):
        _, zone_a, _ = zone_file(ZONE_TEMPLATE, ["127.0.0.1"], [""])
        self.assertEqual(zone_a, {f"ns1.{ZONE}": "127.0.0.1"})

    def test_negative_control_a_dropped_secondary_glue_is_found(self):
        records = [
            r
            for r in build(HOSTS)
            if not (r["type"] == "A" and r["name"] == f"ns3.{ZONE}")
        ]
        findings = delegation_findings(records, ZONE_TEMPLATE)
        self.assertIn("glue A", " ".join(findings))

    def test_a_subzone_outside_its_parent_fails(self):
        with self.assertRaisesRegex(AnsibleFilterError, "is not below"):
            delegation.knot_delegation(
                ZONE,
                "example.net",
                addresses(HOSTS),
                ipv6_addresses(HOSTS, False),
                ds_record(),
            )

    def test_a_second_deploy_finds_every_record_converged(self):
        records = build(HOSTS, dual_stack=True)
        zone = [cloudflare_rr(r) for r in records]
        drifted = [dict(rr, ttl=300) for rr in zone]
        for record in records:
            with self.subTest(name=record["name"], type=record["type"]):
                want = expected(record)
                self.assertIsNotNone(want)
                self.assertTrue(converged(want, zone))
                self.assertFalse(converged(want, drifted))


class TestKnotSubmission(unittest.TestCase):
    def test_knotc_outcomes(self):
        cases = {
            "confirmed": knotc(0, "OK", ""),
            "unready": knotc(1, "", NO_READY_KEY),
            "failed": knotc(1, "", "error: (operation not permitted)"),
        }
        for outcome, result in cases.items():
            with self.subTest(outcome=outcome):
                self.assertEqual(delegation.knot_submission(result), outcome)

    def test_an_error_with_exit_status_0_fails(self):
        result = knotc(0, f"error: [{OWNER}] (no such zone found)", "")
        self.assertEqual(delegation.knot_submission(result), "failed")


if __name__ == "__main__":
    unittest.main()
