# sys-pip-install

## Description

This role installs or upgrades a Python package **system-wide** using the system `pip` (`python3 -m pip`).
It is intended for CLI tools that should be available globally (e.g., maintenance utilities).

> This role depends on `sys-pip`, which ensures that `pip` is installed on the target system.

## Overview

- Ensures the system `pip` is available (via `sys-pip`).
- Installs or upgrades a package specified by `package_name`.
- Designed for non-interactive automation (CI/maintenance hosts).

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.

## Variables

### Required

Set one of the two modes:

- `package_name` (string or list)  
  Name of the Python package to install (e.g., `dockreap`, `backup-docker-to-local`), system-wide with `global_install: true`.
- `requirements_files` (list) together with `virtualenv_path` (absolute path)  
  Requirements files installed in list order into the isolated venv at `virtualenv_path`, which the role creates with `python3 -m venv` when missing. List a file that pins `pip` itself first, so the later files install with that pip. Hash lines in a file are enforced by pip. The role registers `sys_pip_install_result`, whose `changed` tells the caller whether anything was installed.

## Notes / Caveats

- The role checks whether `pip` from `ansible_python_interpreter` supports `--break-system-packages` and only uses it (plus `PIP_BREAK_SYSTEM_PACKAGES=1`) when available.
  This keeps the role compatible with older `pip` versions (e.g., some CentOS/RHEL systems).
- Use with care: installing Python packages system-wide can conflict with OS package management.
  For isolated installs of CLI tools, consider `pipx` instead.
