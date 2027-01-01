"""Bring the images a role builds into the cluster, and hold them there.

k3s passes an image from server to server when it carries the name of a registry
that k3s mirrors. So the server that built it hands it to its own k3s, and the
others get it from there. No registry of that name exists.

A customer's cluster gives no access to its servers. Its images go to a registry
that every server reaches, and the cluster names them by the digest the registry
answered with, so a later push of someone else changes nothing.

Args:
    state: ``imported`` hands images from Docker to k3s, on the server that built
        them. ``pushed`` sends them to the registry instead. ``held`` keeps images
        on a server that may have to start the app after another one is lost, and
        removes the older ones of the role.
    role: the role id.
    registry: the registry name k3s mirrors, or the registry of the customer.
    images: for ``imported`` and ``pushed`` the names in the Compose file, for
        ``held`` the names in the cluster.
    docker_config: for ``pushed`` the directory with the access to the registry.

Returns:
    changed: whether an image was imported, fetched or removed.
    images: with ``imported`` and ``pushed`` the name in the cluster per name in
        the Compose file. It follows the content, so a pod starts anew only for a
        new image.
"""

import re
import subprocess

from ansible.module_utils.basic import AnsibleModule

ARGUMENT_SPEC = {
    "state": {
        "type": "str",
        "required": True,
        "choices": ["imported", "pushed", "held"],
    },
    "role": {"type": "str", "required": True},
    "registry": {"type": "str", "required": True},
    "images": {"type": "list", "elements": "str", "required": True},
    "docker_config": {"type": "path"},
}
DIGEST = re.compile(r"\bdigest: (sha256:[0-9a-f]{64})\b")
PUSHED = "Pushed"
PINNED = "io.cri-containerd.pinned=pinned"
CTR = ("k3s", "ctr", "--namespace", "k8s.io", "images")
CRICTL = ("k3s", "crictl")


class ImageError(Exception):
    """An image does not reach the cluster; the message says why."""


def cluster_name(registry, role, name, identity):
    """
    Args:
        registry: the registry name k3s mirrors, or the registry of the customer.
        role: the role id.
        name: the image as the Compose file names it.
        identity: the id Docker gave its content.

    Returns:
        The name of this content in the cluster. The role is a part of it,
        because two roles may build different images under one name, and so is
        the tag, because one role may build two.
    """
    path, _, tag = name.removeprefix(f"{registry}/").partition(":")
    content = identity.rpartition(":")[2][:16]
    return f"{registry}/{role}/{path}:{tag or 'latest'}-{content}"


class Images:
    """The images of one role on one server.

    Args:
        run: calls a program with its arguments, returns its output and raises
            ``ImageError`` when it fails.
        copy: feeds the output of the first program into the second one, and
            raises ``ImageError`` when either fails.
        registry: as for ``cluster_name``.
        role: the role id.
    """

    def __init__(self, run, copy, registry, role):
        self.run = run
        self.copy = copy
        self.registry = registry
        self.role = role

    def present(self):
        prefix = f"{self.registry}/{self.role}/"
        names = self.run([*CTR, "ls", "--quiet"]).split()
        return {name for name in names if name.startswith(prefix) and "@" not in name}

    def pin(self, name):
        self.run([*CTR, "label", name, PINNED])

    def identity(self, name):
        """
        Args:
            name: an image as the Compose file names it.

        Returns:
            The id Docker gave its content, ``""`` when Docker does not hold it.
        """
        return self.run(
            ["docker", "image", "ls", "--no-trunc", "--format", "{{.ID}}", name]
        ).strip()

    def handed(self, name, present):
        """
        Args:
            name: an image Docker no longer holds, for example after a clean-up.
            present: the images of the role in the cluster.

        Returns:
            The name in the cluster of the one built last.
        """
        stem = cluster_name(self.registry, self.role, name, "")
        held = [item for item in present if f"{item.rpartition('-')[0]}-" == stem]
        if len(held) != 1:
            raise ImageError(
                f"Docker does not hold {name}, and the cluster holds {len(held)} "
                f"images of {self.role} for it; deploy the role to build it"
            )
        return held[0]

    def take(self, names):
        """
        Args:
            names: images the role builds, as the Compose file names them.

        Returns:
            The name in the cluster per image, and whether one was new there.
        """
        found, present = {}, self.present()
        for name in names:
            identity = self.identity(name)
            found[name] = (
                cluster_name(self.registry, self.role, name, identity)
                if identity
                else self.handed(name, present)
            )
        missing = {new: old for old, new in found.items() if new not in present}
        for new, old in missing.items():
            self.run(["docker", "tag", old, new])
            try:
                self.copy(["docker", "save", new], [*CTR, "import", "-"])
            finally:
                self.run(["docker", "image", "rm", new])
            self.pin(new)
        return found, bool(missing)

    def push(self, names):
        """
        Args:
            names: images the role builds, as the Compose file names them.

        Returns:
            The name in the registry per image, with the digest of the answer,
            and whether the registry had to take a layer.
        """
        found, changed = {}, False
        for name in names:
            identity = self.identity(name)
            if not identity:
                raise ImageError(
                    f"Docker does not hold {name}; deploy the role to build it"
                )
            target = cluster_name(self.registry, self.role, name, identity)
            self.run(["docker", "tag", name, target])
            try:
                answer = self.run(["docker", "push", target])
            finally:
                self.run(["docker", "image", "rm", target])
            digest = DIGEST.search(answer)
            if not digest:
                raise ImageError(f"{self.registry} named no digest for {target}")
            found[name] = f"{target.rpartition(':')[0]}@{digest[1]}"
            changed = changed or PUSHED in answer
        return found, changed

    def hold(self, names):
        """
        Args:
            names: every image the role runs, as the cluster names it.

        Returns:
            Whether an image was fetched or removed.
        """
        present = self.present()
        old = sorted(present - set(names))
        if old:
            self.run([*CRICTL, "rmi", *old])
            present = self.present()
        missing = [name for name in names if name not in present]
        for name in missing:
            self.run([*CRICTL, "pull", name])
        for name in names:
            self.pin(name)
        return bool(old or missing)


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    params = module.params
    if params["docker_config"]:
        module.run_command_environ_update = {"DOCKER_CONFIG": params["docker_config"]}

    def resolved(command):
        return [
            module.get_bin_path(command[0], required=True, opt_dirs=["/usr/local/bin"]),
            *command[1:],
        ]

    def run(command):
        code, output, error = module.run_command(resolved(command))
        if code:
            raise ImageError(f"{' '.join(command)}: {error.strip()}")
        return output

    def copy(source, target):
        with subprocess.Popen(
            resolved(source), stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as sender:
            taken = subprocess.run(
                resolved(target),
                stdin=sender.stdout,
                capture_output=True,
                text=True,
                check=False,
            )
            sender.stdout.close()
            complaint = sender.stderr.read().decode()
        failed = [
            f"{' '.join(command)}: {error.strip()}"
            for command, code, error in (
                (source, sender.returncode, complaint),
                (target, taken.returncode, taken.stderr),
            )
            if code
        ]
        if failed:
            raise ImageError("\n".join(failed))

    images = Images(run, copy, params["registry"], params["role"])
    try:
        if params["state"] == "held":
            module.exit_json(changed=images.hold(params["images"]))
        bring = images.push if params["state"] == "pushed" else images.take
        names, changed = bring(params["images"])
    except ImageError as exc:
        module.fail_json(msg=str(exc))
    module.exit_json(changed=changed, images=names)


if __name__ == "__main__":
    main()
