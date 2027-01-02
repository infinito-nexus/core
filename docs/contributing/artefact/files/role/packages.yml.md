# `meta/packages.yml` 📦

This page states the rules for the packages a role installs on its host, and for packages at one exact version.
For general documentation rules such as links, writing style, RFC 2119 keywords, and Sphinx behavior, see [documentation.md](../../../documentation.md).
For every key an entry may carry, see the docstring of [schema.py](../../../../../utils/packages/schema.py). [signed_source.py](../../../../../utils/packages/signed_source.py) lists the keys of a source with its own signing key.

## Placement 📁

- A package that one role installs MUST be declared in `roles/<role>/meta/packages.yml`.
- A package that several roles install MUST be declared in the root file [meta/packages.yml](../../../../../meta/packages.yml), and each of these roles MUST reference it with `shared: true`.
- An entry MUST cover every distribution of [meta/distros.yml](../../../../../meta/distros.yml). An empty list states that the role installs nothing there and MUST carry the reason as `# nocheck: <reason>`.
- The deploy installs every entry in one step before the roles run. A role MUST NOT install such an entry itself. Entries with an exact version come first, so that no other package brings a newer one in.
- An entry that depends on a condition or on an earlier step of its role MUST say `batch: false`. The role then installs it with the `package_install` action and the marker `# nocheck: package-install <reason>`.

## Exact Version 📌

`version` brings a package to exactly that version and holds it there, so that a system update does not move it.

```yaml
example-agent:
  Archlinux: [] # nocheck: its repositories carry only the newest version
  Debian:
    names: [example-agent]
    version: "{{ lookup('config', 'web-app-example', 'services.server.version') }}-1"
  RedHat:
    names: [example-agent]
    version: "{{ lookup('config', 'web-app-example', 'services.server.version') }}-1"
```

- The version itself belongs in `meta/services.yml` of the role, where it can be tuned. The entry reads it with `lookup('config', …)`, which works before the variables of the role are loaded.
- `version` MUST render to the full version the package manager prints, with its release part. A wildcard is refused.
- A release part that names the distribution, such as `-1.el10`, MUST stand under `centos` or `fedora`, because `RedHat` covers both.
- An epoch MUST be left out when it is 0 and MUST be written otherwise, as in `2:1.4.2-1`.
- The deploy checks the rendered version by the same rules and stops before it changes the host.
- Packages that need each other in the same version MUST share one entry, because they can only move together. Every name of an entry gets the same version.
- An entry with `version` MUST use the source `repo`. Its `repo` MUST NOT say `enable_existing` or `pacman_section`.
- `version` MUST NOT be declared for Arch Linux, whose repositories carry only the newest version. The lints [test_packages_registry.py](../../../../../tests/lint/repository/test_packages_registry.py) and [test_packages_plans.py](../../../../../tests/lint/repository/test_packages_plans.py) refuse it.

### Moving to Another Version 🔀

- A higher `version` moves the package up at the next deploy.
- A lower `version` stops the deploy with a message that names both versions. `allow_downgrade: true` next to `version` permits the move and SHOULD be removed once every host has moved.
- Deleting `version` does not lift the hold on a host that already has it. To remove the package, use `state: absent` while `version` is still declared, because only then the hold is lifted.

### How the Version Is Held 🔒

| Package manager | Hold | Where to look on the host |
|---|---|---|
| `apt` | selection `hold` | `apt-mark showhold` |
| `dnf` 4 | the name in `excludepkgs` | `/etc/dnf/dnf.conf` |
| `dnf5` | the built-in version lock | `/etc/dnf/versionlock.toml` |

The install lifts the hold of the packages of this entry, moves them and sets the hold again, also when the move fails. It then reads the version again and stops when the host has another one.
A hold that an administrator set by hand on one of these packages is replaced as well. The declaration owns the version.

## Package Source with a Known Key 🔑

A `repo` with a `baseurl` registers the vendor's own package source.
It MUST name the fingerprint of the signing key.

```yaml
example-agent:
  Archlinux: [] # nocheck: the vendor has no packages for it
  Debian:
    names: [example-agent]
    repo:
      name: example
      description: Example packages
      baseurl: https://packages.example.org/apt
      suite: stable
      components: [main]
      gpgkey: https://packages.example.org/key.asc
      fingerprint: 0123456789ABCDEF0123456789ABCDEF01234567
  RedHat:
    names: [example-agent]
    repo:
      name: example
      description: Example packages
      baseurl: https://packages.example.org/yum/
      gpgkey: https://packages.example.org/key.asc
      fingerprint: 0123456789ABCDEF0123456789ABCDEF01234567
```

- `fingerprint` MUST be the 40 hex digits of the primary key, upper case and without spaces. You MUST take it from a place other than the key file itself, such as the vendor's documentation.
- `baseurl` and `gpgkey` MUST each be one https address.
- The key file MUST be ASCII armored. The deploy stops when it holds no key with that fingerprint, or any further primary key.
- `apt` trusts this key for this source only.
- Every deploy asks for the key file again and writes it to the host. `apt` then knows a longer expiry or a new subkey at once. `rpm` can keep the key it imported first and refuse packages of a new subkey until that key is removed from its keyring.
- When the vendor cannot be reached or its server is overloaded or broken, the key on the host stays in use and the deploy warns. Any other refusal, such as 404, stops the deploy.
- When the vendor changes the key, the deploy stops until the declaration names the new fingerprint.

## Hashed Python Requirements 🐍

A Python program that must come in exact versions SHOULD be installed from a requirements file with hashes.
See the [README of sys-pip-install](../../../../../roles/sys-pip-install/README.md).
