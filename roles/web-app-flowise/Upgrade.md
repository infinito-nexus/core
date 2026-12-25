# Upgrade

## From 17.0.0

Release 17.0.0 mounted the volume at `/root/.flowise`, while Flowise wrote uploaded files to `/home/node/.flowise` inside the container, where they vanish with the container.
The deploy runs [rescue_home.sh](files/shell/rescue_home.sh) before it replaces that container.
In compose mode the script stops the container, copies the files into the volume and hands the volume to the user `node`; Flowise stays down until the new container runs.
Do not remove the old container before the deploy.
In swarm mode the script stops the deploy instead: copy the directory out of the running container, remove the service, deploy again, then copy the files into the new container and give them to `node` with `chown -R node:node`.
