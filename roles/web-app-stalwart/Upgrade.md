# Upgrade

## Webmail data from 17.0.0

Release 17.0.0 kept the address books, identities, signatures and settings of the webmail in the layer of its container, which every recreation deletes and no volume backup holds.
In compose mode the first deploy stops that container and copies its database onto the volume `stalwart_webmail_db` with [carry_over_webmail_db.sh](files/shell/carry_over_webmail_db.sh) before it replaces the container.
When that deploy breaks off, start the old container again by hand; the next deploy copies once more.

Copy `/var/roundcube/db` out of the running webmail container by hand before the last backup with 17.0.0 in two cases, and put it back after the deploy while the webmail is stopped:

- In swarm mode, where nothing is copied.
- On a host whose backup takes no btrfs or ZFS snapshot, because that backup recreates the container and empties the database (`backup.project_hard_restart`).

A second copy sets what lay on the volume aside in `replaced.*` and names that directory in the deploy log.
Look there when address books are missing: a backup between both deploys may have emptied the old container.
These directories hold personal data and no deploy deletes them, so delete them as soon as everybody sees the right address book.
