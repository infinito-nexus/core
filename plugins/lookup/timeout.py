"""Scale a base timeout (seconds) by the global ``TIMEOUT_FACTOR``.

Replaces a bare ``timeout: <seconds>`` task keyword or module argument so every
wait in the codebase scales from one knob: set ``TIMEOUT_FACTOR: 2`` in
group_vars on a slow uplink and every timeout doubles.

    timeout: "{{ lookup('timeout', 3600) | int }}"
    timeout: "{{ lookup('timeout', some_base_var) | int }}"

``TIMEOUT_FACTOR`` is read from the play variables and defaults to 1 (no
scaling) when unset, so the lookup is a value-identical drop-in for the
literal. An explicit ``factor=`` keyword overrides the global for one call.

``network=`` names the network a request of a deployed application crosses. It
replaces the global by the multiplier the provider of that network declares for
its flavor, 1 for clearnet:

    limit: "{{ lookup('timeout', 5, network=(url | urlsplit('hostname') | network_of)) }}"
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.networks.reachability import network

DEFAULT_TIMEOUT_FACTOR = 1


def scaled_timeout(base: Any, factor: Any = DEFAULT_TIMEOUT_FACTOR) -> int:
    """Return ``round(base * factor)`` as an int.

    Args:
        base: Base timeout in seconds (number or numeric string, >= 0).
        factor: Multiplier (number or numeric string, >= 0); TIMEOUT_FACTOR.

    Raises:
        AnsibleError: base or factor is non-numeric or negative.
    """
    try:
        base_val = float(base)
    except (TypeError, ValueError) as exc:
        raise AnsibleError(
            f"lookup('timeout', <base>): base {base!r} is not a number"
        ) from exc
    try:
        factor_val = float(factor)
    except (TypeError, ValueError) as exc:
        raise AnsibleError(
            f"lookup('timeout'): TIMEOUT_FACTOR {factor!r} is not a number"
        ) from exc
    if base_val < 0:
        raise AnsibleError(f"lookup('timeout', <base>): base {base!r} must be >= 0")
    if factor_val < 0:
        raise AnsibleError(f"lookup('timeout'): TIMEOUT_FACTOR {factor!r} must be >= 0")
    return round(base_val * factor_val)


class LookupModule(LookupBase):
    """lookup('timeout', base_seconds[, factor=TIMEOUT_FACTOR | network=<name>])"""

    def _network_factor(self, name: str, variables: dict[str, Any]) -> Any:
        """
        Args:
            name: network the request crosses, as ``network_of`` returns it.
            variables: the variables scope of the lookup.

        Returns:
            The multiplier the network's provider declares for its flavor, 1
            for a network without a provider.
        """
        try:
            provider = network(name).provider
        except ValueError as exc:
            raise AnsibleError(f"lookup('timeout', network=): {exc}") from None
        if provider is None:
            return 1
        config = lookup_loader.get("config", loader=self._loader, templar=self._templar)
        multipliers, flavor = (
            config.run([provider, f"services.{name}.{key}"], variables=variables)[0]
            for key in ("timeout_multipliers", "flavor")
        )
        if flavor not in multipliers:
            raise AnsibleError(
                f"lookup('timeout', network={name!r}): {provider} declares no "
                f"timeout multiplier for its flavor {flavor!r}"
            )
        return multipliers[flavor]

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        terms = terms or []
        if len(terms) != 1:
            raise AnsibleError(
                "lookup('timeout', base_seconds[, factor= | network=]) expects "
                "exactly one positional term (the base timeout in seconds)."
            )
        if "factor" in kwargs and "network" in kwargs:
            raise AnsibleError(
                "lookup('timeout', base_seconds) takes factor= or network=, not both."
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        factor = kwargs.get("factor")
        if "network" in kwargs:
            factor = self._network_factor(kwargs["network"], variables)
        if factor is None:
            factor = variables.get("TIMEOUT_FACTOR", DEFAULT_TIMEOUT_FACTOR)
        return [scaled_timeout(terms[0], factor)]
