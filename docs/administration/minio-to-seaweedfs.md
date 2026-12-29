# Move from MinIO to SeaweedFS 🚚

Use this guide to move the files of your applications from the central MinIO of your server to SeaweedFS.
Both are *stores*: programs that keep the files of other applications.
Inside a store, each application has its own folder, called a *bucket*.
You need no programming skills, but you type commands as `root` and edit two text files.
You move one application at a time, and MinIO keeps its copy until you remove it in step 12.

MinIO needs a successor because its vendor has [archived the project](https://github.com/minio/minio) and marks it as no longer maintained.
The published [security advisories](https://github.com/minio/minio/security/advisories) name no fixed version of this edition for the newest holes, so every day it keeps running is a risk.
Move all applications within a few days, and stop MinIO in step 11 as soon as no application needs it.

The vendor no longer offers the images of MinIO for download.
Your server still has its own copy.
Step 1 saves it, because without it there is no way back.

## Before You Start 🧰

This guide covers one server that runs Docker Compose and uses the central container named `minio`.
It does not cover a Swarm cluster.
It does not cover an application that brings its own MinIO either; you recognize one by a container name such as `gitea-minio` or `opentalk-minio`.
Do not update a server with such an application, because newer versions of the platform have no MinIO at all.

You need:

- A terminal on the server, signed in as `root`.
- The inventory of the server, which is the folder with its settings.
  The examples use the folder `/etc/infinito.nexus/inventories/production` and the host name `localhost`; replace both if yours differ.
- Time without users: an application is offline while you copy its files, which can take hours for a large application.
- The editor `nano`: Ctrl+W searches, Ctrl+O and Enter save, Ctrl+X closes.

These rules hold for the whole page:

- A deploy is good when the lines below `PLAY RECAP` show `failed=0`.
- If a deploy fails, run the command `docker image load` of step 1 again and repeat the deploy once.
  The server deletes images that no container uses when a disk gets full, and a deploy can need both images of MinIO until step 12.
- Where this page tells you to stop, change nothing more: your files are still on MinIO.
  Ask for help as in [Support](../../SUPPORT.md).

If an application already shows no files after an update, read [An Application Started Without Its Files](#an-application-started-without-its-files-) first.
If not, look at the names of all running containers:

```bash
docker ps --format '{{.Names}}'
```

| What you see | What you do |
| --- | --- |
| A name that ends with `-minio` | Stop here. This guide does not cover your server. |
| `minio` and no name that ends with `-minio` | Go on. |

Create a folder that only `root` can open, and save a copy of your settings in it.
The copy contains the passwords of your server, so you delete it at the end:

```bash
mkdir --mode 700 /root/minio-move
cp --archive /etc/infinito.nexus/inventories/production /root/minio-move/inventory
```

The examples use Gitea.
For another application, replace `gitea` with its name everywhere.

### Know What Step 3 Changes ⚠️

Step 3 deploys a version that is newer than `v17.0.0`, before the first file moves.
This deploy converts the databases of your server for good:

| Container | In `v17.0.0` | After step 3 |
| --- | --- | --- |
| `postgres` | PostgreSQL 18 | PostgreSQL 19 |
| `mariadb` | MariaDB 13.0 | MariaDB 13.1 |

Neither of them can go back to the older version.
[Go Back](#go-back-) returns an application to MinIO, but it does not return your server to `v17.0.0`.
Only [Restore a Whole Server](../../roles/svc-bkp-volume-2-local/Restore.md) does that, and it needs these things from before step 3:

- A full backup that you made with `v17.0.0` and put aside, which is part of step 2.
- Your old settings, which you just copied to `/root/minio-move/inventory`.
- The files of Flowise, Decidim, Postmarks and the webmail, if your server has them, because no backup holds them; you copy them in step 2.

The newer version also needs settings that your inventory does not hold yet, and it refuses to deploy without them.
Step 3 adds them and checks the inventory before its first deploy.

An application can have a PostgreSQL of its own, which stays on PostgreSQL 18.
Look for one:

```bash
docker ps --format '{{.Names}} {{.Image}}' | grep -- '-database .*:18'
```

If the answer is empty, go on.
If not, each line starts with the name of such an application, and you have nothing to do for it now.
If it already stopped after an earlier deploy, its data is unharmed, and the deploy of step 13 starts it again.
After step 13 you can move its database to PostgreSQL 19 as in [An Application With Its Own PostgreSQL](../../roles/svc-db-postgres/Upgrade.md#an-application-with-its-own-postgresql-).

## Step 1: Save the Images of MinIO 💿

Do this before anything else.
The server deletes images that no container uses when its disk gets full, and you cannot download these two again.

Look which images you have:

```bash
docker image ls --filter 'reference=quay.io/minio/*'
```

The list needs both of these versions.
Write the ID of each one down; you compare it in [Go Back](#go-back-):

| Image | Version | What it does |
| --- | --- | --- |
| `quay.io/minio/minio` | `RELEASE.2025-09-07T16-13-09Z` | It is MinIO itself. |
| `quay.io/minio/mc` | `RELEASE.2025-08-13T08-35-41Z` | A deploy uses it to connect an application to MinIO. |

Save both images to a file.
If your list shows other versions, write those into the command instead, and leave a missing image out.
It needs about 300 MB of disk space and prints nothing:

```bash
docker image save --output /root/minio-move/minio-images.tar \
  quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z \
  quay.io/minio/mc:RELEASE.2025-08-13T08-35-41Z
```

Test the file.
The command MUST answer with two lines that start with `Loaded image:`:

```bash
docker image load --input /root/minio-move/minio-images.tar
```

A server without a local image of MinIO cannot go back.
If one of the two is missing, or only there in another version, this is what still works:

| Missing | What it means |
| --- | --- |
| `quay.io/minio/minio` | You can move while the container `minio` runs. Once it is stopped, nothing can start it again, so you MUST NOT do step 11 before every bucket is copied and checked. |
| `quay.io/minio/mc` | You can stop and start MinIO, but no deploy can connect an application to it again. |

In both cases:

- Skip the deploy in step 3, because it would stop in the middle, and do everything else there.
  The old containers then run on until a later deploy replaces them, which can already be the one in step 6, and `v17.0.0` itself replaces them once a week.
  Tell your users that they can lose what they upload to Flowise or Decidim or save in Postmarks or the webmail before the end of step 12, and [put the copied files back](#put-the-copied-files-back-) whenever something is missing there.
- A deploy in step 6, 7 or 10 can end with an error about the missing image, or with one that only says `the output has been hidden`.
  Go on if the check after it is good; in step 10, this means that the application runs and shows its files.
- The switch in step 10 is final for the application, so check its copy with special care.
- You MUST NOT replace a missing image with one of the same name from another publisher.

If `quay.io/minio/mc` is missing, also move the applications in this order, whatever step 5 says: Gitea, Open WebUI, all others, Nextcloud.
The deploy of one application can start with another one, and it stops there if that one still uses MinIO.

## Step 2: Make a Backup 💾

### Copy Out What No Backup Holds 🧷

Four applications of `v17.0.0` keep files inside their container.
No backup holds these files, and they are gone as soon as step 3 replaces the container:

| Container | What it holds |
| --- | --- |
| `flowise` | The files that users uploaded to Flowise. |
| `decidim` | The pictures and documents that users uploaded to Decidim while SeaweedFS was not on the server. |
| `web-app-postmarks` | All bookmarks of Postmarks. |
| `stalwart_webmail` | The address books, identities, signatures and settings of the webmail of Stalwart. |

Do this before you start the backup, because the backup can already replace the container of the webmail.
Look which of the four your server has:

```bash
docker ps --format '{{.Names}}' | grep --extended-regexp '^(flowise|decidim|web-app-postmarks|stalwart_webmail)$'
```

If the answer is empty, go on with [the backup](#start-the-backup-%EF%B8%8F).
If not, nobody may use these applications until you put the files back, because what they save in the meantime is lost.

Copy the files of Flowise:

```bash
docker stop flowise
docker cp --archive flowise:/home/node/.flowise/. /root/minio-move/flowise
docker start flowise
```

If the answer of the second command is `Could not find the file`, no user has uploaded a file, and you skip Flowise from here on.

Copy the files of Decidim, where the same answer means the same:

```bash
docker stop decidim
docker cp --archive decidim:/code/storage/. /root/minio-move/decidim
docker start decidim
```

Copy the bookmarks of Postmarks:

```bash
docker stop web-app-postmarks
docker cp --archive web-app-postmarks:/app/.data/. /root/minio-move/postmarks
docker start web-app-postmarks
```

Copy the database of the webmail:

```bash
docker stop stalwart_webmail
docker cp --archive stalwart_webmail:/var/roundcube/db/. /root/minio-move/webmail
docker start stalwart_webmail
```

Look at all copies.
The folder `webmail` MUST contain the file `sqlite.db`:

```bash
ls -l /root/minio-move/flowise /root/minio-move/decidim /root/minio-move/postmarks /root/minio-move/webmail
```

### Start the Backup 🗄️

Show the name of the backup service, then start it with the name you see.
The backup stops some applications for a moment:

```bash
systemctl list-unit-files 'svc-bkp-volume-2-local*.service'
systemctl start NAME-FROM-THE-LIST
```

If the first command lists no name, this server has no backup service, so stop here.
The second command returns when the backup is done, which can take a while.
If it reports an error, stop here.
List the backups:

```bash
ls -d /var/lib/infinito/backup/*/backup-docker-to-local/*
```

The name of each folder is its date and time.
Take the newest one, write its path down, and compare its files with the running store:

```bash
BACKUP=PATH-OF-THE-NEWEST-FOLDER
diff --recursive --brief --exclude .minio.sys \
  "$(docker volume inspect --format '{{ .Mountpoint }}' minio_data)" \
  "$BACKUP/minio_data/files"
```

| Output | Meaning |
| --- | --- |
| Nothing | The backup is complete. |
| A few lines with `Only in` | An application saved or deleted these files after the backup, which is fine. |
| Many lines with `Only in` | A part can be missing. Make a new backup and compare again. |
| `Only in`, and the line ends with the name of a bucket, such as `: gitea` | A whole bucket is missing. Stop here. |
| A line that ends with `differ` | An application changed this file after the backup, or the backup is damaged. Make a new backup and compare again. |

### Put the Backup Aside 📦

This is the last backup that can bring `v17.0.0` back, and the server deletes its oldest backups when the disk gets full.
Check it and copy it to another machine, as in [Before the Update: Keep One Good Backup](../../roles/svc-bkp-volume-2-local/Restore.md#before-the-update-keep-one-good-backup-).
You MUST NOT go on before the check there says `YES`.
Copy the folder `/root/minio-move` to that machine as well, into a folder that only `root` can open.
It holds passwords and the personal data of your users, so the disk there MUST be encrypted.

## Step 3: Get the Version for the Move 🏷️

`v17.0.0` is the last release that can deploy MinIO.
A newer release stops with the message `web-app-minio is no longer part of Infinito.Nexus` and changes nothing on your server.

This guide uses the last state of the platform with MinIO, which is a little newer than `v17.0.0`.
Do not use `v17.0.0` itself for the move:

- Its SeaweedFS has room for only 7 GB per application, and no setting raises it.
- It starts every stopped application again once a week, even in the middle of a copy.

Go to the folder that holds the source code of the platform.
You recognize it by the file `Makefile` and the folder `roles`.
Show the date of the version in it and look for the folder of MinIO:

```bash
git log -1 --format=%cs
ls -d roles/web-app-minio
```

You MUST NOT change to a version that is older than the one you deployed last, because an application may then no longer read its data.
If you got a newer version since your last deploy, `git reflog --date=iso` lists the earlier ones with the day you got them.
After the commands below, the date is the day you ran them.
If you ran them and did not finish the deploy of this step, skip the table and go on right below the commands.

| Version you deployed last | What you do |
| --- | --- |
| Older than 2026-12-24 | Get the version below. |
| From 2026-12-24 or newer, and the folder of MinIO is in it | Stay on it and go on with [Put the Copied Files Back](#put-the-copied-files-back-). |
| Without the folder of MinIO | Read [An Application Started Without Its Files](#an-application-started-without-its-files-). |

Get the version for the move:

```bash
git fetch origin main 019ab1c01c9931d535ac9e4cdcf3655814f8680a &&
git checkout 33be668b9f14370d4e60cd525b9f31605383b61f &&
git checkout 019ab1c01c9931d535ac9e4cdcf3655814f8680a -- \
  cli/administration/inventory/provision/cli.py \
  cli/administration/inventory/user_renames.py \
  cli/administration/inventory/validate/users.py \
  group_vars/all/24_stack.yml \
  plugins/lookup/database.py \
  plugins/lookup/network_driver.py \
  plugins/lookup/network_label.py \
  roles/svc-db-mariadb/tasks/00_core.yml \
  roles/svc-db-postgres/files/python/cluster.py \
  roles/svc-db-postgres/files/sql/databases.sql \
  roles/svc-db-postgres/files/sql/extensions.sql \
  roles/svc-db-postgres/tasks \
  roles/svc-db-postgres/vars/main.yml \
  roles/sys-svc-compose/files/python/network_rekey.py \
  roles/sys-svc-compose/tasks/03_repository.yml \
  roles/sys-svc-compose/tasks/utils/network/create/bridge.yml \
  roles/sys-svc-rdbms/tasks/dedicated_postgres.yml \
  roles/sys-svc-rdbms/tasks/utils/keep_postgres_major.yml \
  roles/web-app-baserow/tasks/01_manager_ops.yml \
  roles/web-app-baserow/vars/main.yml \
  roles/web-app-keycloak/files/python/email_verified.py \
  roles/web-app-keycloak/files/python/keycloak_admin.py \
  roles/web-app-keycloak/tasks/update/06_users/email \
  roles/web-app-matomo/files/php/rbac_reconcile.php \
  roles/web-app-matomo/tasks/10_rbac.yml \
  roles/web-app-mediawiki/files/install/or_update.sh \
  roles/web-app-mediawiki/files/shell/refresh_extensions.sh \
  roles/web-app-mediawiki/tasks \
  roles/web-app-mediawiki/vars/main.yml \
  roles/web-app-nextcloud/files/shell/realign_admin_password.sh \
  roles/web-app-shopware/files/shell/init.sh \
  roles/web-app-suitecrm/files/shell/docker-entrypoint.sh \
  utils/networks/probe.py &&
git -c user.name=root -c user.email=root@localhost commit --no-verify --message 'Repairs for the move from MinIO' &&
make install
```

The second `git checkout` takes repairs from a newer version, and they are under the [license](../../LICENSE.md) of that version.
Without them, the update from `v17.0.0` can stop halfway at Baserow, Keycloak, MariaDB, Matomo, MediaWiki, Nextcloud, PostgreSQL, Shopware, Stalwart, SuiteCRM, Taiga, Wazuh or an application with its own PostgreSQL, and most of them stop there again when you repeat it.
The commit stays on your server and lets you change to another version later.
If one command fails, the ones after it do not run.
Correct what its message names and run the whole block again.

If you run the platform from a Docker image, build the image again instead of `make install`, as in the [Installation Guide](installation.md).
This page is not part of that version, so keep it open in your browser.

A newer version can need settings that your inventory does not hold yet.
Collect the names of your applications and look at them:

```bash
APPS=$(sed --quiet 's/^    \([a-z0-9-]*\):$/\1/p' /etc/infinito.nexus/inventories/production/devices.yml | paste --serial --delimiters ',')
echo "$APPS"
```

The answer MUST show every application of your server, with commas in between.
If a name is missing, write the list by hand, for example `APPS=web-app-minio,web-app-gitea`.
Then add the missing settings and check the inventory:

```bash
infinito administration inventory provision /etc/infinito.nexus/inventories/production \
  --inventory-file /etc/infinito.nexus/inventories/production/devices.yml \
  --host localhost \
  --include "$APPS"
infinito administration inventory validate /etc/infinito.nexus/inventories/production
```

The last line MUST be `Inventory directory is valid against defaults and hosts.`
If it is not, the lines name what is missing or wrong, and nothing has changed on your server yet.
If a line tells you to add an application or says that a group is missing, add its name to the list, for example with `APPS="$APPS,web-app-email"`.
Correct everything else in the file that the line names.
Then run both commands again.

This version changes five applications without a question, so prepare those that your server has.

If you use GitLab, this version replaces it without a look at its unfinished work, which can damage its database.
Sign in to GitLab as an administrator and open **Admin > Monitoring > Background migrations**.
Retry what failed, resume what is paused, and wait until the lists **Queued**, **Finalizing** and **Failed** are empty.

If you use Snipe-IT and `svc-db-openldap` is on your server, this version fills the profiles of the users from the directory for the first time.
A value of the directory then replaces the one in Snipe-IT, and an empty value deletes it, except for the department.
To keep what people typed into Snipe-IT, add these lines to `host_vars/localhost.yml`.
If the entry `web-app-snipe-it:` is already there, put only the missing lines below it:

```yaml
applications:
  web-app-snipe-it:
    services:
      snipe-it:
        ldap:
          ldap_display_name: ""
          ldap_emp_num: ""
          ldap_phone_field: ""
          ldap_mobile: ""
          ldap_jobtitle: ""
          ldap_dept: ""
          ldap_address: ""
          ldap_city: ""
          ldap_state: ""
          ldap_zip: ""
          ldap_country: ""
```

If you use EspoCRM with Keycloak and made teams of your own in EspoCRM, this version removes each user from them at the next sign-in.
No setting prevents this.
Write down the members of each team in **Administration > Teams**, and add them again after step 13.

If you use Moodle and installed plugins in its web interface, they stop working with this version, because it runs only the plugins in its image.
Their files stay on the volume `moodle_code`, and [Bitnami Layout and the Former Code Volume](../../roles/web-app-moodle/README.md#bitnami-layout-and-the-former-code-volume) says more.

If you use Wazuh, this version starts Wazuh 5 without your old alerts and without your agents, and it leaves the data of Wazuh 4 untouched on the server.
Do points 1 to 3 of [Upgrading From Wazuh 4.x](../../roles/web-app-wazuh/README.md#upgrading-from-wazuh-4x) before the deploy below, and points 5 and 6 after it.

From here on, only the backup from step 2 brings `v17.0.0` back.
Update the whole server:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password
```

If it stops and the message contains `pg_upgrade --link`, your disk cannot keep a copy of the old database during the conversion.
You put the backup aside in step 2, so confirm it in `host_vars/localhost.yml` and deploy again.
If the entry `svc-db-postgres:` is already there, put only the missing lines below it:

```yaml
applications:
  svc-db-postgres:
    services:
      postgres:
        upgrade:
          backup_confirmed: true
```

When the deploy is good, change the value to `false`, so that the next conversion asks for a backup too.

MinIO stays in use: the deploy tries to download it, reports that it cannot, and goes on with the images on your server.

### Put the Copied Files Back 📥

Skip an application that you did not copy in step 2.
If you skipped the deploy, put back only what is missing, which can already be the address book of the webmail after the backup, and come back here whenever something else is.

Put the files of Flowise on its volume, where every backup holds them from now on:

```bash
docker cp --archive /root/minio-move/flowise/. flowise:/home/node/.flowise
docker exec --user root flowise chown --recursive node:node /home/node/.flowise
docker restart flowise
```

Put the files of Decidim on its volume.
Every later deploy keeps them there, but no backup holds this volume:

```bash
docker cp --archive /root/minio-move/decidim/. decidim:/code/storage
```

Put the bookmarks of Postmarks back:

```bash
docker stop web-app-postmarks
docker cp --archive /root/minio-move/postmarks/. web-app-postmarks:/app/.data
docker start web-app-postmarks
docker exec --user root web-app-postmarks chown --recursive appuser:appuser /app/.data
docker restart web-app-postmarks
```

No version keeps these bookmarks on a volume yet, so every later deploy of the whole server can empty Postmarks again.
Look right before each such deploy whether your bookmarks are there:

- If they are, put the old copy aside with `mv /root/minio-move/postmarks "/root/minio-move/postmarks-$(date +%F-%H%M)"`, and copy them again as in [Copy Out What No Backup Holds](#copy-out-what-no-backup-holds-).
- If they are not, copy nothing, because the empty list would replace the good one.

After the deploy, put the copy back with the commands above.

Put the database of the webmail back:

```bash
docker stop stalwart_webmail
docker cp --archive /root/minio-move/webmail/. stalwart_webmail:/var/roundcube/db
docker start stalwart_webmail
```

This version still keeps that database inside the container, so the nightly backup and every later deploy can empty it again.
Tell your users that everything they save in the settings and address books of the webmail before step 13 can be lost.
Whenever the address book is empty, repeat the three commands.
Keep the folder `/root/minio-move/webmail` until the end of step 13, and do not copy the webmail out again, because an empty database would replace the good one.

Open your applications and check that they still work.
In Flowise and Decidim, open an uploaded file; in Postmarks, open the bookmarks; in the webmail, open the address book.

## Step 4: Set Up the Copy Tool 🔧

The copy tool is [rclone](https://github.com/rclone/rclone), started from a container, for these reasons:

- It does not depend on the vendor of MinIO, whose own client is [archived](https://github.com/minio/mc) as well.
- It [supports both stores](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) by name.
- It reads the keys from [a file](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/install.md), so they never appear on the command line.
- It can [compare every file](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/commands/rclone_check.md) on both sides after the copy.

Show the user name and the password of MinIO, which stand behind `MINIO_ROOT_USER=` and `MINIO_ROOT_PASSWORD=`:

```bash
docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' minio | grep MINIO_ROOT
```

Create an empty file that only `root` can read:

```bash
install -D --mode 600 /dev/null /root/minio-move/rclone/rclone.conf
nano /root/minio-move/rclone/rclone.conf
```

Paste the following text, replace `USER NAME` and `PASSWORD` in both parts, and save the file.
Both stores use the same account, the one of the platform administrator.

```ini
[minio]
type = s3
provider = Minio
endpoint = http://127.0.0.1:8057
region = us-east-1
access_key_id = USER NAME
secret_access_key = PASSWORD

[seaweedfs]
type = s3
provider = SeaweedFS
endpoint = http://127.0.0.1:8085
region = us-east-1
access_key_id = USER NAME
secret_access_key = PASSWORD
```

Then define a short name for the tool.
It lasts until you close the terminal.
If you see `copytool: command not found` later, run this command again:

```bash
copytool() {
  docker run --rm --network host --volume /root/minio-move/rclone:/config/rclone:ro \
    rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134 "$@"
}
```

Test it.
The command lists the buckets of MinIO, and the name of the bucket is the last word of each line:

```bash
copytool lsd minio:
```

If the answer is `SignatureDoesNotMatch` or `InvalidAccessKeyId`, the user name or the password in the file is wrong.
If the command shows nothing for more than a minute, the store does not run: press Ctrl+C and look for it with `docker ps`.

### Check the Space 📏

Both stores hold a full copy for a while.
Compare the size of your data with the free space of the disk, which is in the column `Avail`:

```bash
copytool size minio:
df --human-readable /var/lib/docker
```

Leave plenty of room, because the server deletes its oldest backups when the disk gets full.

SeaweedFS keeps files in volumes of 1 GB and [refuses new files](https://github.com/seaweedfs/seaweedfs/wiki/S3-API-FAQ) when no volume is free.
It has 7 GB for each application that you switch, and 50 GB on top for all of them together.
If your data needs more, you raise this in step 6.

### Know What Does Not Move 🚫

The copy takes the newest version of every file, with its content type and its metadata.
Everything in this table stays behind:

| What | Why | What you do |
| --- | --- | --- |
| Users and access keys | Each store keeps its own: [users of MinIO](https://github.com/minio/docs/blob/main/source/administration/identity-access-management/minio-identity-management.rst), [users of SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Credentials). | Nothing for the applications of this platform, because the deploy creates their keys. Users you added to MinIO yourself do not exist on SeaweedFS. |
| Policies, the rules for who may do what | Each store keeps its own: [policies of MinIO](https://github.com/minio/docs/blob/main/source/administration/identity-access-management/policy-based-access-control.rst), [policies of SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Bucket-Policies). | Nothing for the applications of this platform. Set your own rules again. |
| Older versions of a file | Both stores can keep them ([versions in MinIO](https://github.com/minio/docs/blob/main/source/administration/object-management/object-versioning.rst), [versions in SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Object-Versioning)), but the copy tool takes the newest one. | Download the older versions you need before you remove MinIO. |
| Object lock, which forbids to delete a file | A bucket gets it only when it is created ([lock in MinIO](https://github.com/minio/docs/blob/main/source/administration/object-management/object-retention.rst), [lock in SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Object-Lock-and-Retention)), and the copy tool creates buckets without it. | Do not move a bucket with locked files with this guide. |
| Signed share links | A signed link belongs to [one access key](https://github.com/minio/docs/blob/main/source/reference/minio-mc/mc-share-download.rst) and [one host name](https://github.com/seaweedfs/seaweedfs/wiki/S3-Nginx-Proxy), and SeaweedFS has another host name. | Create the links again after the move. |
| Tags | They are not among the [metadata that rclone copies](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md). | Set them again if you use them. |

Links to public files that contain `api.minio.s3.` stop working when you stop MinIO in step 11.
This also applies to such links in old posts, in e-mails and on other servers.

## Step 5: Find the Applications 🔎

Every line of this list is one bucket:

```bash
copytool lsd minio:
```

The bucket has the name of its application without the prefix: the bucket `gitea` belongs to `web-app-gitea`.
A bucket that matches no application was made by hand.
You can copy and check it with steps 8 and 9, but this guide does not cover the program that uses it.
Write all names down; you need each of them again.
If you use Mastodon or PeerTube, put them at the top and move them first.
If you use Baserow, decide now whether its files may be open: MinIO shows them only to Baserow itself, but on SeaweedFS anyone who knows the address of a file can open it.

Open the settings of your server:

```bash
nano /etc/infinito.nexus/inventories/production/host_vars/localhost.yml
```

Each application from your list already has an entry below `applications:`, and it uses MinIO because the entry contains `minio:` with `enabled: true`.

## Step 6: Install SeaweedFS 📦

An application that finds SeaweedFS on the server uses it from its next deploy on, with an empty bucket.
If MinIO is enabled for the same application, the deploy stops with `multiple object-store engines enabled`.
So first tell each application to stay where it is.

Add the three `seaweedfs` lines to every application from your list.
They belong directly below the lines of `minio:`, indented in the same way, with spaces and without tabs:

```yaml
applications:
  web-app-gitea:
    services:
      minio:
        enabled: true
        shared: true
      seaweedfs:
        enabled: false
        shared: false
```

You MUST NOT write a name a second time, because the second entry hides the first one and the passwords in it.
If the name of an application or its line `services:` is already there, put only the missing lines below it.

Add the same three lines to `web-app-gitea` and `web-app-openwebui` as well if they run on your server but are not on your list.
The next deploy can already restart these two.
Skip this if SeaweedFS was on the server before you started, because they then keep their files there.

If you need more room, extend the settings of SeaweedFS too.
The entry `web-svc-seaweedfs:` can already be there.
Each step of 1 adds 1 GB, so `max: 300` gives room for about 300 GB:

```yaml
  web-svc-seaweedfs:
    services:
      seaweedfs:
        workspaces:
          max: 300
```

Add SeaweedFS to the inventory and install it:

```bash
infinito administration inventory provision /etc/infinito.nexus/inventories/production \
  --inventory-file /etc/infinito.nexus/inventories/production/devices.yml \
  --host localhost \
  --include 'web-svc-seaweedfs'
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-svc-seaweedfs
```

Now look which applications would change to SeaweedFS:

```bash
grep '"name"' /opt/compose/seaweedfs/volumes/s3/s3.json
```

If the answer is `No such file or directory`, the store is not installed: stop here.
Skip the rest of this check if SeaweedFS was on the server before you started, because the list then also shows applications that already keep their files there.

The name `admin` belongs there, and `anonymous` and `export` can appear.
Every other name is an application that would change to SeaweedFS and leave its files behind.
It keeps them in another place than MinIO, which this guide does not cover.
Add the three `seaweedfs` lines with `false` to each of them and leave them there.
Only OpenTalk needs `enabled: true` and `shared: false`, because it brings its own store.
Then run the second of the two commands above again and repeat the check.

Test the access:

```bash
copytool lsd seaweedfs:
```

An empty answer without an error is correct.

## Step 7: Prepare One Application 🗄️

From here to the end of step 10 the application is offline.
Until then you MUST NOT deploy the whole server or another application.

Stop the application, so that no file changes any more.
You MUST NOT add `-v` to this command, because that deletes the data:

```bash
compose --chdir /opt/compose/gitea down
```

The output ends with `Removed`, which is normal: the data stays on the server.

SeaweedFS has room only for applications whose setting is switched to it.
Before that, it refuses every file with an `InternalError`.
So open the settings again and swap the values of this one application:

```yaml
  web-app-gitea:
    services:
      minio:
        enabled: false
        shared: false
      seaweedfs:
        enabled: true
        shared: true
```

Then deploy the store:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-svc-seaweedfs
```

This deploy can start the application again, which happens with Gitea and Open WebUI.
Its files are not on SeaweedFS yet, so stop it once more right away, whatever application it is:

```bash
compose --chdir /opt/compose/gitea down
```

Look for the name of the application, here `web-app-gitea`, in the list of the store:

```bash
grep '"name"' /opt/compose/seaweedfs/volumes/s3/s3.json
```

If the name is missing, check the lines you changed and deploy the store again.

If you have to give up between here and step 10, do not only swap the values back.
[Go back](#go-back-) instead, because users may have uploaded files to SeaweedFS while the application ran for a moment.

## Step 8: Copy One Application 📤

Copy the bucket.
The command creates it on SeaweedFS, never deletes a file there and never replaces a newer one.
Use this command for every application except Mastodon and PeerTube:

```bash
copytool copy --metadata --update --progress minio:gitea seaweedfs:gitea
```

Mastodon and PeerTube mark each public file on its own, and SeaweedFS [respects this mark](https://github.com/seaweedfs/seaweedfs/wiki/S3-Credentials).
So these two need the two commands below instead, one after the other.
The first one copies the files with the mark, so anyone who knows the address of such a file can open it.
This includes private videos of PeerTube and files of suspended Mastodon accounts, because the tool cannot tell them apart.
If you do not want this, stop here.
The second one copies the rest without the mark: account archives, exports, original videos and unfinished uploads.

The example is PeerTube; for Mastodon, replace `peertube` with `mastodon` in all four places:

```bash
copytool copy --metadata --update --progress --s3-acl public-read --s3-bucket-acl private \
  --exclude '/backups/**' --exclude '/user-exports/**' \
  --exclude '/original-video-files/**' --exclude '/staging/**' \
  minio:peertube seaweedfs:peertube
copytool copy --metadata --update --progress minio:peertube seaweedfs:peertube
```

The option `--s3-bucket-acl private` keeps strangers from [listing the names](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) of all files.
If you copied without the mark by mistake, run the first command again with `--ignore-times` added.

The copy is complete when the last line that starts with `Transferred` shows `100%`.
If it shows `0 B / 0 B, -` instead, there was nothing left to copy, which is good too.
If it stops with an error, for example because the nightly backup stopped a store, run it again.
If every file ends with `InternalError`, SeaweedFS has no free volume.
Compare the size of the bucket with [the space](#check-the-space-), raise `max` as in step 6, and deploy the store again as in step 7.

## Step 9: Check the Copy ✅

First make sure that the application is still stopped.
This command MUST show only one line, the names of the columns:

```bash
compose --chdir /opt/compose/gitea ps
```

If it shows more, stop the application as in step 7 and repeat step 8.

Then compare the content of every file:

```bash
copytool check --download --one-way minio:gitea seaweedfs:gitea
```

The result is good if the output says `0 differences found`.
Keep the option `--download`, because without it the tool cannot compare large files and only mentions this in one line.

If the check finds a difference, repeat step 8 and this step.
If it finds one again, look at the words behind the name of each file:

| Output | What you do |
| --- | --- |
| `sizes differ` or `contents differ` for a few files of Gitea, Open WebUI or an application that already ran on SeaweedFS | Go on. The application has already saved a newer version of them there. |
| `sizes differ` or `contents differ` for any other application | The copy is damaged. Stop here and do not switch the application. |
| `file not in` | The file is missing. Stop here and do not switch the application. |

At last, write the number of files down for the next step:

```bash
copytool size seaweedfs:gitea
```

## Step 10: Switch the Application 🔀

You swapped the settings in step 7 already, so deploy the application.
This also starts it again:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-app-gitea
```

Open the application in your browser as usual and check:

1. Sign in and open an old file or picture.
2. For Mastodon and PeerTube, open an old public picture or video in a private window as well, without signing in.
3. Upload a new file and open it.
4. Run `copytool size seaweedfs:gitea`; after your upload, the number of files is higher than in step 9.

If only the check in the private window fails, you used the wrong copy command for Mastodon or PeerTube.
Run the first of the two commands from step 8 again and add `--ignore-times`.
If something else does not work, [go back](#go-back-).

New files now exist only on SeaweedFS, so make a new backup as in [Start the Backup](#start-the-backup-%EF%B8%8F).
Its folder MUST contain `seaweedfs_data`.

Repeat steps 7 to 10 for the next application.

## Step 11: Stop MinIO 🛑

Do this as soon as no application uses MinIO any more.
Compare the buckets with your list from step 5 once more, and look at the settings of all applications:

```bash
copytool lsd minio:
grep --line-number --after-context 2 ' minio:' /etc/infinito.nexus/inventories/production/host_vars/localhost.yml
```

The line `enabled:` below each `minio:` MUST say `false`.
If it does and every bucket is moved, stop MinIO.
You MUST NOT add `-v` to this command, because that deletes the files:

```bash
compose --chdir /opt/compose/minio down
```

MinIO is no longer reachable, and its files stay on the server.
The health check of the server can report the addresses of MinIO as failed from now on, which is expected.

Now repeat the checks of step 10 for every application you moved.
A picture that is gone now still came from MinIO.
In this case start MinIO again with the two commands from [Go Back](#go-back-), do not go on with step 12, and ask for help as in [Support](../../SUPPORT.md).

No container uses the images of MinIO any more, so the server can delete them at any time.
The file from step 1 is now the only sure copy.
A deploy of the whole server starts MinIO again until you [remove it](#step-12-remove-minio-), so repeat the command after such a deploy.
If the images are gone, this deploy stops with `images missing locally`; load them as in [Go Back](#go-back-) and deploy again.

## Step 12: Remove MinIO 🧹

After this step there is no way back.
You MAY remove MinIO when all of this is true:

- Every bucket from step 5 is copied and checked.
- The `grep` command of step 11 shows `enabled: false` below each `minio:`.
- Every application has worked for at least two weeks while MinIO was stopped.
- You downloaded the older versions of files that you still need.
- A new backup exists, and its folder contains `seaweedfs_data`.
- If you want to keep the old files, the folder `minio_data` of a backup is copied to another place, because the server deletes its oldest backups when the disk gets full.

You delete lines by hand now, so save a fresh copy of your settings first.
Then open the list of what runs on your server:

```bash
cp --archive /etc/infinito.nexus/inventories/production /root/minio-move/inventory-step-12
nano /etc/infinito.nexus/inventories/production/devices.yml
```

Delete the entry of MinIO, which looks like this, and nothing else:

```yaml
    web-app-minio:
      hosts:
        localhost: {}
```

Then open the settings:

```bash
nano /etc/infinito.nexus/inventories/production/host_vars/localhost.yml
```

Delete the entry `web-app-minio:` with everything indented below it.
In every other application, delete the line `minio:` with the lines indented below it, and leave its `seaweedfs:` lines in place.
A newer version of the platform refuses your settings as long as one of these entries is there.
This command shows what is left, and it MUST print nothing:

```bash
grep --recursive --line-number 'minio' /etc/infinito.nexus/inventories/production
```

If you skipped the deploy in step 3, copy the files of Flowise and Decidim once more as in [Copy Out What No Backup Holds](#copy-out-what-no-backup-holds-), because the next deploy replaces their containers.
If you use Postmarks, look at its bookmarks now, even if you did not skip that deploy, and do what [Put the Copied Files Back](#put-the-copied-files-back-) says about them.

Then deploy the whole server, still with the version from step 3.
This updates every application and takes a while, so choose a quiet hour:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password
```

If you skipped the deploy in step 3, [put the copied files back](#put-the-copied-files-back-) once more now.
If you did not, put only the bookmarks of Postmarks back.

This deploy removes the program and its folder `/opt/compose/minio`.
The first deploy of the whole server with a newer version does the same, so MinIO is gone from your server after step 13 at the latest.

The files of MinIO stay on the disk until you delete them.
The next command deletes them for good, so run it only after the deploy above has finished without an error.
If Docker answers `volume is in use`, MinIO is still installed:

```bash
docker volume rm minio_data
```

At last, delete the folder with the images, the keys and the copies of your settings, and also its copy on the other machine.
If you copied Flowise, Decidim, Postmarks or the webmail in step 2, do this only at the end of step 13.
Do this even if you decide to keep the files of MinIO, because it contains the passwords of your server and personal data of your users:

```bash
rm -r /root/minio-move
```

## Step 13: Update the Server ⬆️

Now you can update to a newer version.
If you use Postmarks, first look at its bookmarks and do what [Put the Copied Files Back](#put-the-copied-files-back-) says about them.
Get it in the folder that holds the source code of the platform, add the missing settings and check the inventory as in step 3, and deploy the whole server as in the [Deploy Guide](deploy.md).

The newer version keeps the database of the webmail on a volume of its own.
If you copied Flowise, Decidim, Postmarks or the webmail in step 2, open an uploaded file, the bookmarks and the address book after this deploy.
If one of them is empty, put its copy back once more as in [Put the Copied Files Back](#put-the-copied-files-back-).
Then delete the folder `/root/minio-move` and its copy on the other machine, as at the end of step 12.
Until a version keeps the bookmarks of Postmarks on a volume, copy them to another folder before every later update and put them back after it.

If the deploy stops with `web-app-minio is no longer part of Infinito.Nexus`, nothing was changed on your server.
The message lists each entry that is still there:

- If you finished steps 1 to 12, delete these entries as in step 12 and deploy again.
- If not, delete nothing and begin with [Before You Start](#before-you-start-).

## Go Back 🔙

You can go back until you remove MinIO in step 12.
This returns an application to MinIO, while the server stays on the version from step 3.
You need both images from step 1 and the version from step 3.

Run these two commands in any case.
The first one brings the images back if the server has deleted them.
The second one starts the MinIO that is still in its folder and downloads nothing; if MinIO runs already, it changes nothing:

```bash
docker image load --input /root/minio-move/minio-images.tar
compose --chdir /opt/compose/minio up --detach --pull never
```

If the answer is `No such image`, this server has no local image of MinIO and cannot start it again.
Test the access with `copytool lsd minio:`.

Files that arrived after the switch exist only on SeaweedFS, so copy them back.
These commands are the same for every application, Mastodon and PeerTube included:

```bash
compose --chdir /opt/compose/gitea down
copytool copy --metadata --update --progress seaweedfs:gitea minio:gitea
copytool check --download --one-way seaweedfs:gitea minio:gitea
```

The output MUST say `0 differences found`.
If it says `directory not found`, SeaweedFS holds no files of this application, and there is nothing to copy back.
Files that were deleted after the switch are still on MinIO, although the application no longer shows them.

Then set `minio` to `true` and `seaweedfs` to `false` for this application, as in step 6, and deploy it as in step 10.
This deploy tries to download MinIO, reports that it cannot, and goes on with the image on your server.
Look at the images again as in step 1: their IDs MUST be the ones you wrote down.

The copy on SeaweedFS stays where it is.
To move the application once more, start again with step 7.

### An Application Started Without Its Files 🆘

This happens when somebody deleted the entries of MinIO and deployed a version without it.
The application then uses SeaweedFS or a folder of its own, and it shows none of its old files.
They are still in the volume `minio_data`, so you MUST NOT delete it.

Stay on the version you deployed last.
Create the folder as in [Before You Start](#before-you-start-), save the images as in step 1, and make a backup as in step 2.
If `docker ps` does not show `minio`, start it with the two commands from [Go Back](#go-back-).

If this fails because the folder `/opt/compose/minio` does not exist, a deploy of the whole server has removed the program, but not its files.
Look for the folder `roles/web-app-minio` in the folder that holds the source code of the platform:

- If it is there, your version still knows MinIO.
  Put the entry of `web-app-minio` back into `devices.yml` as step 12 shows it, and give each application the lines for `minio` and `seaweedfs` as step 6 shows them.
  Begin with step 3 and skip the rest of this section.
  The deploy installs MinIO again with the images on your server, and it finds the old files.
- If it is not there, start MinIO [by hand](#start-minio-by-hand-%EF%B8%8F) and come back.

If MinIO runs, set up the copy tool as in step 4.
Until you are done, deploy single applications only, because a deploy of the whole server removes MinIO from its folder again.

Look whether the application already uses SeaweedFS:

```bash
grep '"name"' /opt/compose/seaweedfs/volumes/s3/s3.json
```

| Result | What you do |
| --- | --- |
| Its name is there | Stop it with `compose --chdir /opt/compose/gitea down`, then do steps 8 to 10. The copy keeps every file that users uploaded in the meantime. |
| Its name or the whole file is missing | Do steps 6 to 10 and leave out every `minio:` line. Files that users uploaded in the meantime stay in the folder of the application, which this guide does not cover, so save them first. |

When every application shows its files again, do step 11.
If you started MinIO by hand, stop it with `docker rm --force minio` instead of the `compose` command there.
After two weeks, delete the copy of `/root/minio-move` on the other machine.
Then delete what is left of MinIO, and nothing brings it back:

```bash
docker volume rm minio_data
rm -rf /opt/compose/minio /root/minio-move
```

### Start MinIO by Hand 🖐️

Do this only if the section above sends you here.
MinIO then answers on the server itself and is not reachable from the internet.

Create a file that only `root` can read:

```bash
install -D --mode 600 /dev/null /root/minio-move/minio.env
nano /root/minio-move/minio.env
```

Paste these two lines and replace `NEW PASSWORD` with a long password of letters and digits that you use nowhere else:

```ini
MINIO_ROOT_USER=administrator
MINIO_ROOT_PASSWORD=NEW PASSWORD
```

Start MinIO with the old files.
If your list from step 1 shows another version, write that one into the command:

```bash
docker run --detach --name minio --pull never \
  --publish 127.0.0.1:8057:9000 --volume minio_data:/data \
  --env-file /root/minio-move/minio.env \
  quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z server /data
```

If the answer is `No such image`, this server has no local image of MinIO: stop here and ask for help.
In step 4, write these two values into the part `[minio]` only.
The part `[seaweedfs]` needs the user name and the password of the platform administrator.

### Restore MinIO From the Backup 🚑

Do this only if the files on MinIO itself are damaged.
It replaces everything in MinIO with the state of the backup, for every application at once.
The databases of the applications stay as they are, so an application can list a file that is no longer there.

1. Stop each application whose settings contain `minio:` with `enabled: true`, as in step 7.
2. Restore the backup and start MinIO:

   ```bash
   BACKUP=PATH-FROM-STEP-2
   compose --chdir /opt/compose/minio down
   infinito administration recover volume "$BACKUP/minio_data/files" localhost
   docker image load --input /root/minio-move/minio-images.tar
   compose --chdir /opt/compose/minio up --detach --pull never
   ```

   The command with `recover volume` first makes a new backup of the current state and then overwrites the volume `minio_data` on the server `localhost`.
   It is done when a line starts with `OK:` and contains `restored from`.
3. Run `copytool size minio:` and look whether the number of files is what you expect.
4. Deploy each application from the first point again, as in step 10.

For the deploy commands, see the [Deploy Guide](deploy.md).
For the settings of the store, see [SeaweedFS](../../roles/web-svc-seaweedfs/README.md).
