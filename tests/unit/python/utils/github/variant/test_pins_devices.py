# covers: utils/github/variant/pins.py utils/github/variant/pools.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.github.variant import pins, pools


def _row_architectures(devices: dict[str, list[str]], app: str, pool, services=()):
    with (
        mock.patch.object(pins, "get_role_architectures", return_value=[]),
        mock.patch.object(
            pins,
            "get_role_requires_devices",
            side_effect=lambda role: devices.get(role, []),
        ),
    ):
        return pins.row_architectures(app, pool, services)


class RowArchitecturesDevicesTest(unittest.TestCase):
    def test_a_role_requiring_kvm_never_draws_arm64(self) -> None:
        allowed = _row_architectures(
            {"svc-virt-x": ["/dev/kvm"]}, "svc-virt-x", pools.ARCHITECTURES
        )
        self.assertNotIn("arm64", allowed)
        self.assertEqual(allowed, ("amd64",))

    def test_a_role_without_devices_keeps_both_architectures(self) -> None:
        allowed = _row_architectures({}, "web-app-b", pools.ARCHITECTURES)
        self.assertEqual(allowed, pools.ARCHITECTURES)

    def test_a_service_in_the_closure_requiring_kvm_narrows_the_row(self) -> None:
        allowed = _row_architectures(
            {"svc-virt-x": ["/dev/kvm"]},
            "web-app-b",
            pools.ARCHITECTURES,
            ("svc-virt-x",),
        )
        self.assertEqual(allowed, ("amd64",))

    def test_a_device_without_an_architecture_binding_keeps_both(self) -> None:
        allowed = _row_architectures(
            {"web-app-b": ["/dev/dri/renderD128"]}, "web-app-b", pools.ARCHITECTURES
        )
        self.assertEqual(allowed, pools.ARCHITECTURES)

    def test_an_empty_intersection_aborts_naming_role_and_device(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            _row_architectures({"svc-virt-x": ["/dev/kvm"]}, "svc-virt-x", ("arm64",))
        self.assertIn("svc-virt-x", str(raised.exception))
        self.assertIn("/dev/kvm", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
