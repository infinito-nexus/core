import unittest

from utils.kubernetes.capacity import check, memory, requested
from utils.kubernetes.errors import CapacityError
from utils.kubernetes.model import Context
from utils.kubernetes.render import render

GIB = 2**30


def manifests(services):
    return render(
        {"services": services},
        Context("web-app-demo", {}, {}.__getitem__, {}.get, 512, 60, "svc-entry", ()),
    ).manifests()


def service(reservation, **extra):
    return {
        "image": "app:1",
        "cpus": 1,
        "mem_limit": "4g",
        "mem_reservation": reservation,
        **extra,
    }


class TestMemory(unittest.TestCase):
    def test_every_suffix_kubernetes_reports(self):
        cases = {
            "16Gi": 16 * GIB,
            "16303384Ki": 16303384 * 1024,
            "1G": 10**9,
            "512": 512,
            512: 512,
        }
        for quantity, expected in cases.items():
            with self.subTest(quantity):
                self.assertEqual(memory(quantity), expected)

    def test_an_unknown_quantity_fails(self):
        for quantity in ("1.5Gi", "16gb", "100m", ""):
            with self.subTest(quantity), self.assertRaises(CapacityError):
                memory(quantity)


class TestRequested(unittest.TestCase):
    def test_every_replica_counts(self):
        rendered = manifests({"app": service("1g", deploy={"replicas": 3})})
        self.assertEqual(requested(rendered), 3 * GIB)

    def test_only_the_largest_one_shot_counts(self):
        rendered = manifests(
            {
                "app": service(
                    "1g",
                    depends_on={
                        "small": {"condition": "service_completed_successfully"},
                        "large": {"condition": "service_completed_successfully"},
                    },
                ),
                "small": service("1g"),
                "large": service("2g"),
            }
        )
        self.assertEqual(requested(rendered), 3 * GIB)


class TestCheck(unittest.TestCase):
    NODES = ("8Gi", "8Gi", "16Gi")

    def test_the_largest_node_is_left_out(self):
        check(manifests({"app": service("16g")}), self.NODES, 0)
        with self.assertRaisesRegex(CapacityError, r"16385 MiB .* 16384 MiB"):
            check(manifests({"app": service("16g")}), self.NODES, 2**20)

    def test_pods_outside_the_deploy_count(self):
        with self.assertRaises(CapacityError):
            check(manifests({"app": service("8g")}), self.NODES, 8 * GIB + 1)

    def test_a_single_node_is_measured_alone(self):
        check(manifests({"app": service("8g")}), ("8Gi",), 0)
        with self.assertRaises(CapacityError):
            check(manifests({"app": service("9g")}), ("8Gi",), 0)

    def test_a_cluster_without_nodes_fails(self):
        with self.assertRaisesRegex(CapacityError, "no node"):
            check(manifests({"app": service("1g")}), (), 0)
