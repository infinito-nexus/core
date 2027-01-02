# recover

Uniform recovery for the `svc-bkp-*` backup roles. One command wraps each
role's `files/python/recover.py` behind a single grammar and drives a full
disaster recovery in the correct order.

## Usage

```
infinito administration recover <type> <source> <target> [--preview] [--no-safety-backup]
# equivalently: python3 -m cli.administration.recover ...
```

- `<type>`: `device` | `nfs` | `volume` | `secrets` | `full`
- `<source>`: see [Source grammar](#source-grammar)
- `<target>`: host to restore onto

The complete model is machine-readable in [`schema.yml`](schema.yml).

## Flow

```mermaid
flowchart TD
    S["source"]
    S -->|"/dev or image file"| DEV["device: LUKS open + mount"]
    S -->|"[user@]host (backup tree)"| PULL["rsync pull tree"]
    S -->|"[user@]host:/dev (block)"| SSH["ssh: device recover on host"]
    S -->|"[user@]host:/image"| PIMG["rsync pull image"]
    S -->|"directory"| DIR["backup root"]

    DEV --> ROOT["local backup root"]
    PULL --> ROOT
    SSH -->|"rsync pull tree"| ROOT
    PIMG --> DEV
    DIR --> ROOT

    ROOT --> NFS["nfs -> export base"]
    NFS --> VOL["volume -> docker volume(s)"]
    VOL --> SEC["secrets -> system paths"]
    SEC --> T["target host recovered"]
```

## Types

| type | restores | source |
|---|---|---|
| `device` | LUKS device/image → local backup root | `<device>[:subpath][:gen][:/restore-dir]` |
| `nfs` | `<generation>/files` → NFS export base (`/srv/nfs`); `<generation>/files/<subtree>:<export-base>/<subtree>` → one subtree | files-dir or `[user@]host:/path` |
| `volume` | snapshot → docker volume | `.../<volume>/files` or host |
| `secrets` | snapshot → host secret paths | `<generation>/files` |
| `full` | every backup-stored type, in order | backup-root, host, or device |

## Source grammar

A colon suffix on `<source>` is classified by shape:

- `:/absolute/path` → restore destination (overrides the default target)
- `:relative` → device on-device snapshot subpath
- `:YYYYMMDDHHMMSS` → device generation (14 digits, default: newest)
- a source **not** starting with `/` → remote `[user@]host[:/path]`, rsync-pulled (`nfs` / `volume` / `full`)
- `[user@]host:/dev/...` → a device on the host, recovered over ssh then pulled; `[user@]host:/image` → the image is pulled and recovered locally (`device` / `full`)

The device LUKS passphrase is prompted interactively on a terminal, or read
from stdin when piped (`printf '%s' "$pass" | recover device ...`).

## full

`recover full <source> <target>` recovers every type present in the backup,
in order, adapting to the source:

- **device** (`/dev/sdb1`, image file) → device step first (restores the tree to its restore-root), then `nfs → volume → secrets`
- **host** (`[user@]host`) → rsync-pull the whole backup tree, then `nfs → volume → secrets`
- **backup-root** (a directory) → discover + recover `nfs → volume → secrets` directly

Under the root it recovers the newest generation of each repo
(`backup-nfs-to-local`, `backup-docker-to-local`, `backup-secrets-to-local`),
expanding `volume` per docker volume. A `backup-docker-to-local` generation
always adds a `database` step after its volumes: it replays the dumps and
fails on a database volume of the target the generation lacks. That step only
runs on the target itself, since the credentials live in the target's
`databases.csv`, so `full` onto a remote target refuses such a tree before it
recovers anything; run `full` on the target with `localhost` instead. Every
step builds its command before the first one runs, and every step runs even
after another failed; the run exits with the first failure's code.

A generation is whole when it carries the stamp `directory_stemp.json`.
When the newest one of a repo carries none and an older one does, `full` still recovers the newest, names both on stderr and ends with 2.
What the newest one lacks is then recovered from the older one with `volume` or `database`.

## Safety

Each recover mirrors a snapshot with `rsync -aHAX --delete` and first runs the
role's backup unit as a rollback point. `--no-safety-backup` skips that
(only when the target holds nothing worth saving: fresh host / empty /
disposable). `--preview` prints the exact commands without running them.

A tree pulled from a remote host, or recovered from a remote device, lands in
an owner-only stage under a random name in the temp directory, never under a
fixed `/tmp` path. A remote block device is recovered into a directory the
host's own `mktemp -d` creates, which is removed after the pull. `full`
removes its local stage after every run, failed or not, so a failed run pulls
the tree again; a stage that cannot be removed is named in a warning. The
standalone `device` recovery of a remote source keeps its tree, since it is the
result, and prints where it lies.

## Layout

| file | responsibility |
|---|---|
| `recoverers.py` | abstract `Recoverer` + one subclass per type, source parsing/validation |
| `full.py` | `full` orchestration: resolve source, discover repos, recover in order |
| `remote.py` | remote device source: recover over ssh or pull the image, then pull the tree |
| `stage.py` | owner-only staging directories, local and on the remote host |
| `paths.py` | standard filesystem layout (backup root, export base, secrets, mount) |
| `__main__.py` | argparse entry + dispatch |
| `schema.yml` | the recovery schema |

## Examples

```
recover nfs     /backup/HASH/backup-nfs-to-local/GEN/files host01
recover volume  /backup/HASH/backup-docker-to-local/GEN/matomo_data/files host01
recover secrets /backup/HASH/backup-secrets-to-local/GEN/files host01
recover device  /dev/sdb1:usb-backup:20260710153000:/tmp/restored host01
recover nfs     user@srchost:/backup/HASH/backup-nfs-to-local/GEN/files host01
recover full    /var/lib/infinito/backup localhost
recover full    user@srchost localhost
recover full    /dev/sdb1:usb-backup localhost
recover device  user@srchost:/dev/sdb1:usb-backup host01
recover device  user@srchost:/backup/usb.img:usb-backup host01
```
