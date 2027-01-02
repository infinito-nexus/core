# Install Scripts

This directory contains scripts that install and bootstrap host-side tooling used by the project.

- 📦 Install Python, Ansible, and lint dependencies for supported environments
- 🐧 Install ad-hoc APT packages for CI and workflow jobs via `apt.sh`
- 📦 Build and install distro package metadata via `package.sh` (Arch/Debian/Ubuntu/Fedora)
- 🏷️ Give the release its version late in the image build: `neutral.sh` copies `pyproject.toml` and `packaging/` with the version 0.0.0 and without the release history, so the layers with Python and the tools stay cached over a release. At the end `package.sh refresh` builds and installs the small meta package once more with the real version
- 🗂️ Copy the repository into a fresh package build workspace via `stage.sh`, a tar pipe instead of rsync, because rsync's local copy waits for an in-container signal that hosts stacking AppArmor onto containers refuse
- 🪞 Point an Ubuntu image's apt sources at `INFINITO_APT_UBUNTU_MIRRORS` (amd64) and `INFINITO_APT_UBUNTU_PORTS_MIRRORS` (arm64, which the archive mirrors do not carry), read from [ubuntu.txt](../../meta/mirrors/ubuntu.txt) and [ubuntu-ports.txt](../../meta/mirrors/ubuntu-ports.txt), via `apt-mirrors.sh`, run first in the image build: every `apt-get update` first measures each mirror for at most 5 s and puts the fastest first, the others stay as fallback, since apt itself leaves a mirror that fails or stays silent for 10 s but never one that only crawls; without `curl` in the image the declared order counts; images of other distros are left untouched
- 🏖️ Install OS-level Claude Code sandbox dependencies (`bubblewrap`, `socat`) via `sandbox.sh`, covering Debian, Ubuntu, Fedora, CentOS/RHEL/Rocky/Alma, and Arch; also exposed as `make install-agent`
- 🧊 Install the ext4, btrfs and zfs userlands via `filesystem.sh` (distro packages, EPEL for btrfs on CentOS, the AUR PKGBUILD for zfs on Arch, the zfsonlinux repository on Fedora/CentOS); the kernel side comes from the host
- 🐍 Bootstrap virtual environments and editable project dependencies
- 🛠️ Keep host preparation separate from lint, build, and test execution

The scope of this folder is installation and bootstrap.
Lint execution, build workflows, and test orchestration should stay in their dedicated script directories.
