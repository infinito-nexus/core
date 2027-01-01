# Install Scripts

This directory contains scripts that install and bootstrap host-side tooling used by the project.

- 📦 Install Python, Ansible, and lint dependencies for supported environments
- 🐧 Install ad-hoc APT packages for CI and workflow jobs via `apt.sh`
- 📦 Build and install distro package metadata via `package.sh` (Arch/Debian/Ubuntu/Fedora)
- 🗂️ Copy the repository into a fresh package build workspace via `stage.sh`, a tar pipe instead of rsync, because rsync's local copy waits for an in-container signal that hosts stacking AppArmor onto containers refuse
- 🪞 Point an Ubuntu image's apt sources at `INFINITO_APT_UBUNTU_MIRRORS` (amd64) and `INFINITO_APT_UBUNTU_PORTS_MIRRORS` (arm64, which the archive mirrors do not carry), read from [ubuntu.txt](../../meta/mirrors/ubuntu.txt) and [ubuntu-ports.txt](../../meta/mirrors/ubuntu-ports.txt), via `apt-mirrors.sh`, run first in the image build: every `apt-get update` first measures each mirror for at most 5 s and puts the fastest first, the others stay as fallback, since apt itself leaves a mirror that fails or stays silent for 10 s but never one that only crawls; without `curl` in the image the declared order counts; images of other distros are left untouched
- 📥 Load one pinned file from the fastest of its official addresses via `apt-mirrors.sh fetch`, which leaves an address that fails, falls silent or stays below a given rate, and refuses a file without the pinned checksum; roles reach it through [fetch.yml](../../tasks/utils/fetch.yml)
- 🏖️ Install OS-level Claude Code sandbox dependencies (`bubblewrap`, `socat`) via `sandbox.sh`, covering Debian, Ubuntu, Fedora, CentOS/RHEL/Rocky/Alma, and Arch; also exposed as `make install-agent`
- 🧊 Install the ext4, btrfs and zfs userlands via `filesystem.sh` (distro packages, EPEL for btrfs on CentOS, the AUR PKGBUILD for zfs on Arch, the zfsonlinux repository on Fedora/CentOS); the kernel side comes from the host
- 🐍 Bootstrap virtual environments and editable project dependencies
- 🛠️ Keep host preparation separate from lint, build, and test execution

The scope of this folder is installation and bootstrap.
Lint execution, build workflows, and test orchestration should stay in their dedicated script directories.
