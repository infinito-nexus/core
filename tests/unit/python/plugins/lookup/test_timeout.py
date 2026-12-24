# covers: ansible.cfg
"""Unit tests for the timeout lookup plugin.

Pins the scaling contract:

* factor unset -> identity (value-identical drop-in for the literal).
* TIMEOUT_FACTOR from play vars scales the base.
* an explicit ``factor=`` kwarg overrides the global.
* ``network=`` replaces the global by the multiplier of the network's provider.
* numeric strings are coerced; non-numeric / negative base or factor raises.
* exactly one positional term is required.
"""

from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import timeout

MULTIPLIERS = {"near": 3, "far": 7}


class _DummyTemplar:
    def __init__(self, available_variables=None):
        self.available_variables = available_variables or {}

    def template(self, value):
        return value


class TestTimeoutLookup(unittest.TestCase):
    def _make(self, variables):
        lm = timeout.LookupModule()
        lm._templar = _DummyTemplar(variables)
        lm._loader = None
        return lm

    def _over(self, network, *, flavor):
        """
        Args:
            network: the ``network=`` keyword of the lookup.
            flavor: the flavor svc-net-tor runs in.

        Returns:
            What a base of 10 seconds becomes while TIMEOUT_FACTOR is 5.
        """
        answers = {
            ("svc-net-tor", "services.tor.flavor"): flavor,
            ("svc-net-tor", "services.tor.timeout_multipliers"): MULTIPLIERS,
        }
        variables = {"TIMEOUT_FACTOR": 5}
        with mock.patch.object(timeout, "lookup_loader") as loader:
            loader.get.return_value.run.side_effect = lambda terms, variables: [
                answers[tuple(terms)]
            ]
            return self._make(variables).run([10], variables=variables, network=network)

    def test_a_tor_request_waits_by_the_multiplier_of_the_flavor(self):
        self.assertEqual(self._over("tor", flavor="near"), [30])
        self.assertEqual(self._over("tor", flavor="far"), [70])

    def test_a_clearnet_request_keeps_the_base(self):
        self.assertEqual(self._over("clearnet", flavor="far"), [10])

    def test_a_flavor_without_a_multiplier_raises(self):
        with self.assertRaisesRegex(AnsibleError, "unheard"):
            self._over("tor", flavor="unheard")

    def test_an_unknown_network_raises(self):
        with self.assertRaisesRegex(AnsibleError, "unknown network 'moon'"):
            self._over("moon", flavor="far")

    def test_factor_and_network_together_raise(self):
        with self.assertRaisesRegex(AnsibleError, "not both"):
            self._make({}).run([10], variables={}, factor=2, network="clearnet")

    def test_factor_unset_is_identity(self):
        lm = self._make({})
        self.assertEqual(lm.run([3600], variables={}), [3600])

    def test_factor_one_is_identity(self):
        vars_ = {"TIMEOUT_FACTOR": 1}
        lm = self._make(vars_)
        self.assertEqual(lm.run([3600], variables=vars_), [3600])

    def test_factor_two_doubles(self):
        vars_ = {"TIMEOUT_FACTOR": 2}
        lm = self._make(vars_)
        self.assertEqual(lm.run([600], variables=vars_), [1200])

    def test_fractional_factor_rounds(self):
        vars_ = {"TIMEOUT_FACTOR": 1.5}
        lm = self._make(vars_)
        self.assertEqual(lm.run([100], variables=vars_), [150])

    def test_string_base_coerced(self):
        vars_ = {"TIMEOUT_FACTOR": 2}
        lm = self._make(vars_)
        self.assertEqual(lm.run(["300"], variables=vars_), [600])

    def test_string_factor_coerced(self):
        vars_ = {"TIMEOUT_FACTOR": "2"}
        lm = self._make(vars_)
        self.assertEqual(lm.run([300], variables=vars_), [600])

    def test_explicit_factor_kwarg_overrides_global(self):
        vars_ = {"TIMEOUT_FACTOR": 5}
        lm = self._make(vars_)
        self.assertEqual(lm.run([100], variables=vars_, factor=3), [300])

    def test_zero_base_stays_zero(self):
        vars_ = {"TIMEOUT_FACTOR": 4}
        lm = self._make(vars_)
        self.assertEqual(lm.run([0], variables=vars_), [0])

    def test_no_term_raises(self):
        lm = self._make({})
        with self.assertRaises(AnsibleError):
            lm.run([], variables={})

    def test_too_many_terms_raises(self):
        lm = self._make({})
        with self.assertRaises(AnsibleError):
            lm.run([1, 2], variables={})

    def test_non_numeric_base_raises(self):
        lm = self._make({})
        with self.assertRaises(AnsibleError):
            lm.run(["abc"], variables={})

    def test_negative_factor_raises(self):
        vars_ = {"TIMEOUT_FACTOR": -1}
        lm = self._make(vars_)
        with self.assertRaises(AnsibleError):
            lm.run([100], variables=vars_)

    def test_none_terms_raises(self):
        lm = self._make({})
        with self.assertRaises(AnsibleError):
            lm.run(None, variables={})


if __name__ == "__main__":
    unittest.main(verbosity=2)
