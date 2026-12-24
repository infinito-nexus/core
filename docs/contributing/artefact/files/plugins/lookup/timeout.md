# `timeout` lookup ⏱️

Contributor-facing rules for the [timeout.py](../../../../../../plugins/lookup/timeout.py) lookup plugin.
For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../../documentation.md).

## Lookup Forms 🧭

The base is a number of seconds, and every form returns whole seconds.

| Form | Returns |
|---|---|
| `lookup('timeout', <base>)` | The base times `TIMEOUT_FACTOR`, or the base while that variable is unset. |
| `lookup('timeout', <base>, factor=<number>)` | The base times `<number>`. |
| `lookup('timeout', <base>, network='<network>')` | The base times the multiplier of the network, or the base for a network without a provider, such as `clearnet`. |

`factor` and `network` exclude each other, and an unknown network fails the lookup.

## Which Form To Use 🚦

- A wait of the deploy itself, such as a task `timeout:`, MUST use the first form, so `TIMEOUT_FACTOR` stretches it on a slow host.
- A request limit that a role writes into the configuration of an application SHOULD use `network=` when the request can cross Tor. `TIMEOUT_FACTOR` does not touch it, because it describes the deploy and not the running application.
- The network MUST come from the address the application calls: `network=(<url> | urlsplit('hostname') | network_of)`. A block that renders for an onion address only MAY name `'tor'` directly.
- Roles MUST NOT multiply such a limit by `services.tor.timeout_multipliers` themselves.

## Multipliers 🧅

The multiplier of `tor` is the entry of `services.tor.timeout_multipliers` for the flavor in `services.tor.flavor`, both from [services.yml](../../../../../../roles/svc-net-tor/meta/services.yml) of `svc-net-tor`.
An inventory overrides either value under `applications.svc-net-tor.services.tor`.
A flavor without a multiplier fails the lookup.
