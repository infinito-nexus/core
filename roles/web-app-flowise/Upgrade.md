# Upgrade

## From 17.0.0

Release 17.0.0 mounted the volume at `/root/.flowise`, while Flowise wrote uploaded files to `/home/node/.flowise` inside the container, where they vanish with the container.
The deploy runs [rescue_home.sh](files/shell/rescue_home.sh) before it replaces that container.
In compose mode the script stops the container, copies the files into the volume and hands the volume to the user `node`; Flowise stays down until the new container runs.
Do not remove the old container before the deploy.
In swarm mode the script copies the files out of every container of the service, running or stopped, on every node of the inventory, and the deploy then scales the old service to 0.
Copy the directory out of the running container yourself before you update a swarm: the update may restart Docker, swarm then starts a new container, and a host short of disk space removes the old one before the script reaches it.
A file uploaded in the seconds between the copy and that stop is lost, so update while nobody works in Flowise.
When the old service should run but none of its tasks does, the deploy stops and changes nothing: get the service running, then deploy again.
A service scaled to 0 has no container left to copy from, so the deploy replaces it without a copy: do not scale it to 0 yourself before the deploy.
