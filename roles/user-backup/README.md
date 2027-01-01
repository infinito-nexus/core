# User for Backup Provider

## Description

This role sets up a dedicated backup user (`backup`) for performing secure backup operations. It creates the user, configures a restricted SSH environment with a custom `authorized_keys` template and an SSH wrapper script, and grants sudo rights for a read-only rsync sender. This configuration helps ensure controlled and secure access specifically for backup processes.

## Overview

The role is a critical component in a secure backup scheme. By isolating backup operations to a dedicated user, it minimizes the risk of unauthorized actions. The role configures the SSH environment so that only specific, allowed commands can be executed, and it grants passwordless sudo only for a read-only rsync sender, so a leaked backup key can read the backup tree but cannot write files or read outside it.

## Purpose

The purpose of this role is to enhance the security of your backup system by providing a dedicated user with strict command restrictions. This controlled environment limits the potential damage from a compromised backup account while still allowing efficient backup operations.

## Features

- **User Creation:** Creates a dedicated `backup` user with a home directory.
- **SSH Environment Setup:** Establishes a secure `.ssh` directory and deploys a restricted `authorized_keys` file via a Jinja2 template.
- **SSH Wrapper Script:** Implements a custom SSH wrapper that logs and filters incoming SSH commands, enforcing security policies.
- **Sudo Configuration:** Grants passwordless sudo for one root-owned command only, `backup-rsync-sender`, pinned to the backup root. It accepts the read-only `rsync --server --sender` shape of a pull, exactly one source directory inside the backup root, and an allowlist of options; every write-capable option (`--log-file`, `--remove-source-files`, receiver mode), symlink following, protected args and any second source path are refused.
- **Folders Of Root:** Owns the backup tree down to the folder of each kind of backup. A folder of root with the group `backup` and the mode `0750` is one the account may only list, and the role leaves it with root.
- **Integration:** Supports seamless integration with your backup infrastructure by limiting the backup user's permissions to only the required commands.

## Other Resources

For more details on how the role works and advanced configuration options, please see the related references below:

- [Ansible Playbooks Lookups](https://docs.ansible.com/ansible/latest/user_guide/playbooks_lookups.html#id3)
- [Restrict SSH to rsync](http://gergap.de/restrict-ssh-to-rsync.html)
- [SSH Command Restrictions via authorized_keys](https://www.thomas-krenn.com/de/wiki/Ausf%C3%BChrbare_SSH-Kommandos_per_authorized_keys_einschr%C3%A4nken)
- [Rsync and sudo integration](https://askubuntu.com/questions/719439/using-rsync-with-sudo-on-the-destination-machine)
