# Shell opened in a container

## What it means

Somebody opened a shell that waits for commands inside a running container, for example with `docker exec -it CONTAINER bash`.
Health checks, single commands and shells an Ansible run opens are left out.
A shell that a program inside the container starts by itself, for example after an attack over the network, makes no such finding.
Whoever has such a shell reads the secrets of the application and can change its data.

## How urgent it is

Look at it at once.
It is harmless only when one of your administrators says that it was them.

## Three checks

1. Ask the administrators whether one of them opened the shell at the time of the finding.
2. Read who was signed in on the host at that time with `last` and `journalctl _COMM=sshd`.
3. Compare the files of the container with its image by `docker diff CONTAINER` and look for programs that do not belong there.

## How to stop it

End the session of the person on the host and take away the SSH key it came in with.
Keep the lines of the container, then create the container again from its image.
Change the passwords and tokens the container could read.

## Known false alarms

An administrator who repairs something by hand.
A deploy that opens a shell in a container of another swarm node, because only the node with the Ansible run knows about it.
