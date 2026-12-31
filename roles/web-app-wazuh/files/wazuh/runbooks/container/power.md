# A container may do what nobody declared

## What it means

A new container is privileged, uses the network or the processes of the host, has the capability `SYS_ADMIN` or holds the socket of the container engine, and its role does not declare that right.
With each of them a program inside the container can reach far into the host, with most of them it can take it over.

## How urgent it is

Look at it at once.

## Three checks

1. Read the text of the finding: it names the container and the right.
2. Ask the administrators whether one of them started the container, and compare the time with the last deploy.
3. Read the image of the container with `docker inspect CONTAINER` and check whether it comes from a source you use.

## How to stop it

Stop and remove the container when nobody knows it, and treat the host as taken over: keep its lines and change its keys.
When a role needs the right, add it to `watch.powers` in `roles/sys-svc-wazuh-agent/meta/services.yml`, where the lint asks for it as well.

## Known false alarms

A container an administrator starts by hand to look for an error, for example with `--network host`.
