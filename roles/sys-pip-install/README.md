# sys-pip-install

## Description

This role installs or upgrades a Python package **system-wide** using the system `pip` (`python3 -m pip`).
It is intended for CLI tools that should be available globally (e.g., maintenance utilities).
It also installs a requirements file with hashes into a virtual environment of its own.

> This role depends on `sys-pip`, which ensures that `pip` is installed on the target system.

## Overview

- Ensures the system `pip` is available (via `sys-pip`).
- Installs or upgrades a package specified by `package_name`.
- Installs exactly the files a `requirements_file` names by hash.
- Designed for non-interactive automation (CI/maintenance hosts).

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.

## Variables

### One package

- `package_name` (string)  
  Name of the Python package to install (e.g., `dockreap`, `backup-docker-to-local`).

### A requirements file with hashes

- `requirements_file` (string): path of the requirements file on the host. The calling role puts it there first.
- `virtualenv_path` (string): absolute path of the virtual environment. The role creates it when it is missing.

Every line needs an exact version and at least one hash, dependencies included:

```text
example==1.4.2 --hash=sha256:0f1e2d...
```

`pip` stops the install when a package or one of its dependencies has no hash, and when a downloaded file does not match.
It takes wheels only and fetches no build tools, because those would come without a hash.
It does not look again at a package that the environment already holds in the named version, so a hash that changes or goes missing later is not noticed. A new `virtualenv_path` checks every hash again.
Set either `package_name` or `requirements_file`, never both.
For packages of the distribution in an exact version, see [packages.yml.md](../../docs/contributing/artefact/files/role/packages.yml.md).

## Notes / Caveats

- The role checks whether `pip` from `ansible_python_interpreter` supports `--break-system-packages` and only uses it (plus `PIP_BREAK_SYSTEM_PACKAGES=1`) when available.
  This keeps the role compatible with older `pip` versions (e.g., some CentOS/RHEL systems).
- Use with care: installing Python packages system-wide can conflict with OS package management.
  For isolated installs of CLI tools, consider `pipx` instead.
