# Upgrade

The `listmonk` service command runs `./listmonk --upgrade --yes` on every container start, so schema migrations apply automatically when a new image is deployed.

## From 18.0.0 and older without `web-svc-seaweedfs`

These releases kept the uploaded pictures in `/listmonk/uploads` inside the container, where they vanished with it.
The deploy now runs [rescue_uploads.sh](files/shell/rescue_uploads.sh) before it replaces that container and copies them into the volume `listmonk_uploads`.
Do not remove the old container before the deploy.
In compose mode Listmonk stays down from the copy until the new container runs.
In swarm mode the script copies the pictures out of every container of the service on every node, and the deploy then scales the old service to 0; a picture uploaded in the seconds between is lost.
Pictures of containers that earlier deploys replaced are gone and have to be uploaded again.
