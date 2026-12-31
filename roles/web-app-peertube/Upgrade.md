# Upgrade

Every deploy brings existing data to the pinned `services.peertube.version` without manual upgrade stops:

1. Before the pinned image starts, the role reads the release it recorded in `peertube.release` in the compose instance directory and `application.migrationVersion` from the database. `LAST_MIGRATION_VERSIONS` in [peertube_upgrade.py](filter_plugins/peertube_upgrade.py) maps the migration version to the release that wrote the data. The older of the two is the release the data is on.
2. The deploy waits up to 30 minutes for the server migrations and checks that the database reached the migration version of the pinned image.
3. It runs every `dist/scripts/migrations/peertube-X.Y.js` of the pinned image above the release of the data, oldest first.
4. When the `peertube_assets` volume may hold the client of another image, it empties the volume and recreates the container, so Docker seeds the volume from the pinned image.
5. It records the pinned release in `peertube.release`. For a [fork](README.md#running-a-fork) it adds the image, or the commit of a build, and the last migration.
6. When the videos lie in the object store, it compares what an unsigned request can read with the privacy of each video and corrects the files that differ. A second deploy finds nothing to correct. A video that is uploaded as private and published later plays for everybody after the next deploy.

Before the image of a fork starts, the role already records the release of the data, the new image and the last migration of the fork, and marks that record as `incomplete`. When the deploy stops halfway, the next one still knows that the server of a fork may have changed the data, and it replaces the web client.

Data written by a newer release than the pinned one stops the deploy.
A deploy that stops because of the data has already written the refused image into `compose.yml`. Do not start the stack by hand before a later deploy completes, because the server would change the data on its start.
A pin missing from `LAST_MIGRATION_VERSIONS` fails the unit tests and the deploy. Add the `LAST_MIGRATION_VERSION` of the new release from `server/core/initializers/constants.ts` of its tag.

## Forks with migrations of their own

PeerTube stores one number, the last migration it ran, and on its start runs only the migrations above it. That has consequences for a fork that adds migrations:

- **Declare the number.** `services.peertube.fork.migration_version` is the last migration of the fork. Without it, the first deploy migrates the data, records the number the server reached, and then stops. Set the key to the number in the message and deploy again. When that deploy stops before it records the number, and the database does not run at the next one, the role refuses any other image that comes without the key: start the database and deploy again. When the first deploy of a new instance stopped before it created a database, for example because the image of the fork did not build, delete `peertube.release` in the directory of the instance instead.
- **The way back is a backup.** The upstream image does not take over data that carries the migrations of a fork. At the same release the number of the data is too high for it. A later upstream release would silently skip its own migrations up to that number, so the role refuses it as well. Restore a backup from before the fork, or stay on the fork until upstream ships the same change and convert the data by hand. When the fork declares the same number as its upstream release, the role cannot tell the restored data from the data of the fork: delete `peertube.release` after the restore.
- **An older checkout refuses the record of a fork.** A checkout of this repository from before fork support reads a `peertube.release` of one line only and stops at a longer one, so return to the upstream image with the current checkout first.

The role cannot check the order inside the fork. When a fork moves to a new upstream release, its own migrations need numbers that let every migration of that release still run on existing data.

See the [upstream Docker guide](https://docs.joinpeertube.org/install/docker) for the manual procedure.
