# Move from MinIO to SeaweedFS 🚚

Use this guide to move the files of your applications from the central MinIO of your server to SeaweedFS.
You need no programming skills, but you type commands as `root` and edit two text files.
You move one application at a time, and MinIO keeps its copy until the last step.

MinIO needs a successor because its vendor has [archived the project](https://github.com/minio/minio) and marks it as no longer maintained.
The published [security advisories](https://github.com/minio/minio/security/advisories) name no fixed version of this edition for the newest holes, so MinIO MUST NOT be reachable from the internet.
This platform publishes MinIO under `api.minio.s3.` and `console.minio.s3.` of your domain.
Step 7 stops MinIO as soon as no application needs it, so move all applications within a few days.

## Before You Start 🧰

This guide covers one server that runs Docker Compose and uses the central container named `minio`.
It does not cover a Swarm cluster.
It does not cover an application that brings its own MinIO either; you recognize one by a container name such as `gitea-minio`.

You need:

- A terminal on the server, signed in as `root`.
- The inventory of the server.
  The examples use the folder `/etc/infinito.nexus/inventories/production` and the host name `localhost`; replace both if yours differ.
- The user name and the password that MinIO uses.
  They are in the file `/opt/compose/minio/.env/env`, behind `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD`.
  Quotes around the password do not belong to it, and inside the quotes `$$` stands for `$`, `\\` for `\` and `\"` for `"`.
- Time without users: an application is offline while you copy its files.
- The editor `nano`: Ctrl+W searches, Ctrl+O and Enter save, Ctrl+X closes.

Save a copy of your settings before you change them.
It contains the passwords of your server, so only `root` may read it, and you delete it at the end:

```bash
cp --archive /etc/infinito.nexus/inventories/production /root/inventory-before-move
```

The examples use Gitea.
For another application, replace `gitea` with its name everywhere.

### Set Up the Copy Tool 🔧

The copy tool is [rclone](https://github.com/rclone/rclone), started from a container, for these reasons:

- It does not depend on the vendor of MinIO, whose own client is [archived](https://github.com/minio/mc) as well.
- It [supports both stores](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) by name.
- It reads the keys from [a file](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/install.md), so they never appear on the command line.
- It can [compare every file](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/commands/rclone_check.md) on both sides after the copy.

Create a folder and an empty file that only `root` can read:

```bash
mkdir --mode 700 /root/minio-move
install --mode 600 /dev/null /root/minio-move/rclone.conf
nano /root/minio-move/rclone.conf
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
It lasts until you close the terminal, so repeat this step in every new terminal:

```bash
copytool() {
  docker run --rm --network host --volume /root/minio-move:/config/rclone:ro \
    rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134 "$@"
}
```

Test it.
The command lists the buckets of MinIO, and a bucket is the folder of one application.
The name of the bucket is the last word of each line:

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

SeaweedFS keeps files in volumes and [refuses new files](https://github.com/seaweedfs/seaweedfs/wiki/S3-API-FAQ) when no volume is free.
On this platform a volume holds 1 GB, and the default settings give room for about 50 GB plus 7 GB for each application.
If you need more, raise the number when you [install SeaweedFS](#step-3-install-seaweedfs-).

### Know What Does Not Move 🚫

The copy takes the newest version of every file, with its content type and its metadata.
Everything in this table stays behind:

| What | Why | What you do |
| --- | --- | --- |
| Users and access keys | [MinIO](https://github.com/minio/docs/blob/main/source/administration/identity-access-management/minio-identity-management.rst) and [SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Credentials) each keep their own. | Nothing for the applications of this platform, because the deploy creates their keys. Users you added to MinIO yourself do not exist on SeaweedFS. |
| Policies | [MinIO](https://github.com/minio/docs/blob/main/source/administration/identity-access-management/policy-based-access-control.rst) and [SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Bucket-Policies) each store their own rules. | Nothing for the applications of this platform. Set your own rules again. |
| Older versions of a file | [MinIO](https://github.com/minio/docs/blob/main/source/administration/object-management/object-versioning.rst) and [SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Object-Versioning) can both keep versions, but [rclone](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) copies the newest one. | Download the older versions you need before you remove MinIO. |
| Object lock | Both [MinIO](https://github.com/minio/docs/blob/main/source/administration/object-management/object-retention.rst) and [SeaweedFS](https://github.com/seaweedfs/seaweedfs/wiki/S3-Object-Lock-and-Retention) switch it on only when a bucket is created, and [rclone](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) sets no lock by default. | Do not move a bucket with locked files with this guide. |
| Signed share links | A signed link belongs to [one access key](https://github.com/minio/docs/blob/main/source/reference/minio-mc/mc-share-download.rst) and [one host name](https://github.com/seaweedfs/seaweedfs/wiki/S3-Nginx-Proxy), and SeaweedFS has another host name. | Create the links again after the move. |
| Tags | [rclone](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) does not list them among the metadata it copies. | Set them again if you use them. |

Links to public files that contain `api.minio.s3.` stop working when you stop MinIO in step 7.
This also applies to such links in old posts, in e-mails and on other servers.

## Step 1: Make a Backup 💾

Show the name of the backup service, then start it with the name you see.
The backup stops some applications for a moment:

```bash
systemctl list-unit-files 'svc-bkp-volume-2-local*.service'
systemctl start NAME-FROM-THE-LIST
```

The second command returns when the backup is done, which can take a while.
If it reports an error, do not go on.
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
| `Only in`, and the line ends with the name of a file | An application saved or deleted this file after the backup, which is fine for a few files. |
| `Only in`, and the line ends with the name of a folder, or there are many lines | A part can be missing. Make a new backup and compare again. |
| `Only in`, and the line ends with the name of a bucket, such as `: gitea` | A whole bucket is missing. Do not go on. |
| A line that ends with `differ` | An application changed this file after the backup, or the backup is damaged. Make a new backup and compare again. |

## Step 2: Find the Applications 🔎

Every line of this list is one bucket:

```bash
copytool lsd minio:
```

The bucket has the name of its application without the prefix: the bucket `gitea` belongs to `web-app-gitea`.
A bucket that matches no application was made by hand.
You can copy and check it with steps 4 and 5, but this guide does not cover the program that uses it.
Write all names down; you need each of them again.

Open the settings of your server:

```bash
nano /etc/infinito.nexus/inventories/production/host_vars/localhost.yml
```

Each application from your list already has an entry below `applications:`, and it uses MinIO because the entry contains `minio:` with `enabled: true`.

## Step 3: Install SeaweedFS 📦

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

If you need more room than the default, extend the settings of SeaweedFS as well.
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

Skip this check if SeaweedFS was on the server before you started, because the list then also shows applications that already keep their files there.

The name `admin` belongs there, and `anonymous` and `export` MAY appear.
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

## Step 4: Copy One Application 📤

Do this step only while the application still uses MinIO.
After the switch in step 6, the same commands would replace newer files with old ones.

Stop the application, so that no file changes during the copy:

```bash
compose --chdir /opt/compose/gitea down
```

The output ends with `Removed`, which is normal: the data stays on the server.
You MUST NOT add `-v` to this command, because that deletes the data.

Now copy the bucket.
The command creates it on SeaweedFS and never deletes a file there.
Use this command for every application except Mastodon and PeerTube:

```bash
copytool copy --metadata --progress minio:gitea seaweedfs:gitea
```

Use these two commands instead for Mastodon and PeerTube, one after the other.
For Mastodon, replace `peertube` with `mastodon` everywhere:

```bash
copytool copy --metadata --progress --s3-acl public-read --s3-bucket-acl private \
  --exclude '/backups/**' --exclude '/user-exports/**' --exclude '/original-video-files/**' \
  minio:peertube seaweedfs:peertube
copytool copy --metadata --progress minio:peertube seaweedfs:peertube
```

These two applications mark each public file on its own, and SeaweedFS [respects this mark](https://github.com/seaweedfs/seaweedfs/wiki/S3-Credentials).
The first command copies the files with this mark, so anyone who knows the address of such a file can open it.
MinIO already serves every file of these two applications in this way, so the copy opens nothing new.
It includes videos that are private, internal or protected by a password in PeerTube, because the tool cannot tell them apart.
Step 6 says how to close them.
The second command copies the rest without the mark: account archives, exports and original videos.
The option `--s3-bucket-acl private` keeps strangers from [listing the names](https://github.com/rclone/rclone/blob/v1.76.1/docs/content/s3.md) of all files.
If you copied without the mark by mistake, run the first command again with `--ignore-times` added.

Baserow opens its files as well: MinIO shows them only to the application, but on SeaweedFS anyone who knows the address of a file can open it.
If your tables hold personal files, decide before the copy whether you accept this.

The copy is complete when the last line that starts with `Transferred` shows `100%`.
If it stops with an error, for example because the nightly backup stopped a store, run it again.

For a large bucket, you can run the copy once before you stop the application, and again after you stopped it.
The second run copies only what is new, so the application is offline for a shorter time.

## Step 5: Check the Copy ✅

Compare the content of every file:

```bash
copytool check --download --one-way minio:gitea seaweedfs:gitea
```

The result is good if the output says `0 differences found`.
Keep the option `--download`, because without it the tool cannot compare large files and only mentions this in one line.

Then compare number and size on both sides:

```bash
copytool size minio:gitea
copytool size seaweedfs:gitea
```

If the check finds a difference, repeat step 4 and this step.
Do not switch the application before the check is good.

Both numbers are equal if you copied once.
If you copied more than once, SeaweedFS MAY hold more files, because the application deleted them on MinIO in between.
Delete them on SeaweedFS as well:

```bash
copytool sync --metadata minio:gitea seaweedfs:gitea
```

You MUST NOT run this command after step 6, because it then deletes every new file on SeaweedFS.

Run `copytool size seaweedfs:gitea` once more and write the number of files down for the next step.

## Step 6: Switch the Application 🔀

Open the settings again and swap the values of this one application:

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

Deploy the application, which also starts it again:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-app-gitea
```

Open the application in your browser as usual and check:

1. Sign in and open an old file or picture.
2. For Mastodon and PeerTube, open an old public picture or video in a private window as well, without signing in.
3. Upload a new file and open it.
4. Run `copytool size seaweedfs:gitea`; after your upload, the number of files is higher than in step 5.

If only the check in the private window fails, you used the wrong copy command for Mastodon or PeerTube.
[Go back](#go-back-), then repeat steps 4 to 6 and add `--ignore-times` to the first of the two commands.
If something else does not work, [go back](#go-back-) as well.

In PeerTube, now close each old video that is private, internal or protected by a password:

1. Set its privacy to `Unlisted` and save. Until the next point, anyone with the link can watch it.
2. Set the privacy back to the old value, with the password if it had one, and save. PeerTube then [marks its files anew](https://github.com/Chocobozzz/PeerTube/blob/v9.0.1/server/core/lib/video-privacy.ts).
3. Open the address of its file in a private window: the server MUST refuse it.

New files now exist only on SeaweedFS, so make a new backup as in step 1.
Its folder MUST contain `seaweedfs_data`.

Repeat steps 4 to 6 for the next application.

## Step 7: Stop MinIO 🛑

Do this as soon as no application uses MinIO any more.
Compare the buckets with your list from step 2 once more, and look at the settings of all applications:

```bash
copytool lsd minio:
grep --line-number --after-context 4 ' minio:' /etc/infinito.nexus/inventories/production/host_vars/localhost.yml
```

If every bucket is moved and no `minio:` is followed by `enabled: true`, stop MinIO:

```bash
compose --chdir /opt/compose/minio down
```

MinIO is no longer reachable, and its files stay on the server.
The health check of the server MAY report the addresses of MinIO as failed from now on, which is expected.
A deploy of the whole server starts it again until you [remove MinIO](#remove-minio-), so repeat the command after such a deploy.

## Go Back 🔙

You can go back until you remove MinIO.
If you stopped MinIO in step 7, deploy it first, which starts it again:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password \
  --id web-app-minio
```

Files that arrived after the switch exist only on SeaweedFS, so copy them back.
These commands are the same for every application, Mastodon and PeerTube included:

```bash
compose --chdir /opt/compose/gitea down
copytool copy --metadata --progress seaweedfs:gitea minio:gitea
copytool check --download --one-way seaweedfs:gitea minio:gitea
```

The output MUST say `0 differences found`.
Files that were deleted after the switch are still on MinIO, although the application no longer shows them.

Then set `minio` to `true` and `seaweedfs` to `false` for this application, as in step 3, and deploy it as in step 6.
The copy on SeaweedFS stays where it is.
To move the application once more, start again with step 4, and use the command `sync` of step 5.

### Restore MinIO From the Backup 🚑

Do this only if the files on MinIO itself are damaged.
It replaces everything in MinIO with the state of the backup, for every application at once.
The databases of the applications stay as they are, so an application MAY list a file that is no longer there.

1. Stop each application whose settings contain `minio:` with `enabled: true`, as in step 4.
2. Restore the backup and start MinIO:

   ```bash
   BACKUP=PATH-FROM-STEP-1
   compose --chdir /opt/compose/minio down
   infinito administration recover volume "$BACKUP/minio_data/files" localhost
   infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
     --password-file /etc/infinito.nexus/inventories/production/.password \
     --id web-app-minio
   ```

   The command with `recover volume` first makes a new backup of the current state and then overwrites the volume `minio_data` on the server `localhost`.
   It is done when a line starts with `OK:` and contains `restored from`.
3. Run `copytool size minio:` and look whether the number of files is what you expect.
4. Deploy each application from the first point again, as in step 6.

## Remove MinIO 🧹

After this part there is no way back.
You MAY remove MinIO when all of this is true:

- Every bucket from step 2 is copied and checked.
- The `grep` command of step 7 shows no `enabled: true` below `minio:`.
- Every application has worked with SeaweedFS for at least two weeks.
- You downloaded the older versions of files that you still need.
- A new backup exists, and its folder contains `seaweedfs_data`.
- If you want to keep the old files, the folder `minio_data` of a backup is copied to another place, because the server deletes its oldest backups when the disk gets full.

Open the list of what runs on your server:

```bash
nano /etc/infinito.nexus/inventories/production/devices.yml
```

Delete the entry of MinIO, which looks like this, and nothing else:

```yaml
    web-app-minio:
      hosts:
        localhost: {}
```

The entry `web-app-minio` in `localhost.yml` can stay, because it does nothing without this one.
Then deploy the whole server.
This updates every application and takes a while, so choose a quiet hour:

```bash
infinito administration deploy dedicated /etc/infinito.nexus/inventories/production/devices.yml \
  --password-file /etc/infinito.nexus/inventories/production/.password
```

The files of MinIO stay on the disk until you delete them.
The next command deletes them for good, so run it only after the deploy above has finished without an error.
If Docker answers `volume is in use`, MinIO is still installed:

```bash
docker volume rm minio_data
```

At last, delete the file with the keys and the copy of your settings.
Do this even if you decide to keep the files of MinIO, because both contain passwords:

```bash
rm -r /root/minio-move /root/inventory-before-move
```

For the deploy commands, see the [Deploy Guide](deploy.md).
For the settings of the store, see [SeaweedFS](../../roles/web-svc-seaweedfs/README.md).
