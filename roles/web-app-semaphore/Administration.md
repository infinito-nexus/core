# Administration

## Single point of failure

Semaphore is a single point of failure for every workspace.
Its database holds each workspace project with its templates, inventories, repositories, environments and runner rows, and its key store holds the private half of every workspace's repository read key.
While Semaphore is down, no workspace task, no `workspace apply`, no `members` task and no provisioning runs, for any workspace.

## Restart

Semaphore keeps its queue and its running tasks in memory, so its own start knows nothing of the tasks a stop cut off.
The container therefore starts [start_server.py](./files/python/start_server.py), which settles them first:

- A task that had a runner ends as `stopped`, before the server accepts a new one. Its runner then ends the job too. It is not run again, because nobody knows how far it came. When such a stop fails, the server repeats it once it runs.
- A task that waited in the queue ends as `stopped` as well and is ordered again under the account that ordered it, as soon as the server answers. The message of the new task ends in `(again after a restart: task <number>)` with the number of the old one. Whoever follows a task by its number, like a shop, looks for that message once its task is `stopped`. When several tasks name the same number, the newest one counts. From the second restart on, `(first ordered as task <number>)` stands before it, and the task keeps the place of that first number among the others.
- A waiting task is not ordered again when it is older than `services.semaphore.restart.queue_hours` of [meta/services.yml](./meta/services.yml), when its account is gone or may not run the template any more, or when its template asks for a secret, which Semaphore never stores. An order that takes access back, which is a `remove`, an `uninvite` or a `sync` that suspends a workspace, never ends for its age alone: an old one is dropped only when a newer order that waited as well repeats or undoes it, whether that one is too old itself or not.
- A waiting task is not ordered again either when a newer task with the same template and the same values has succeeded since.
- A waiting order of the shop is dropped when a newer one decided the same: the role of the same member, the same invitation, whether the same workspace exists. Otherwise a role somebody lost would come back. The older one ends as `stopped`, and its number appears in no message. Orders about somebody else run.
- A waiting `remove` or `uninvite` takes access back, so only a newer `add`, `invite`, `remove` or `uninvite` for the same member or invitation drops it, and only one that succeeded or that the new server still has to run.
- When the shop suspended or resumed the workspace since, a waiting order about a member or an invitation runs with the newer value, also when the newer order waits itself. A waiting `sync` or `list` is dropped then.
- For every other template the newer task counts only when it had the same values. Somebody who orders in the first seconds after a restart may see that task run before one that waited.
- When the server fails while it orders a waiting task again, the task stays as it is, and so do the later ones of its project that name the same workspace, or none when it names none. A new task the server already took is stopped unless a runner has it, and one it left behind as `error` without a runner takes no place. The same start tries again a few times within minutes, and after that the next start does, within `queue_hours` unless the order takes access back. An order that fails at every start stays `waiting` and is named in the log each time: stop it plainly once its cause is known. Only an answer that refuses the order (HTTP 403, 404, 409 or 422) ends it at once. HTTP 400 does not, because Semaphore v2.20.26 gives it for a failed read of its database as well.
- A waiting task that its owner stopped in the meantime stays stopped.
- A task that another task started, as Semaphore does for `autorun`, ends without a new one, because nobody who may order it is known.
- The oldest waiting task of every project goes first, then the second one of each, so the long queue of one customer holds up nobody else.

The search for these tasks holds up the start by at most 10 seconds for one project and two minutes for all. What it did not reach is searched again while the server runs.
When the answer to an order gets lost although the server took it, the program finds that task by its message: one that still waits is stopped and ordered again, and one a runner has takes the place of the old one.
The log of the container names every task it settles by its number and project, with the reason.
Whatever goes wrong with these tasks, the server starts.
Stop a waiting task plainly and never by force: after a forced stop Semaphore v2.20.26 still gives it a place on its runner, and a runner with a single place then takes no later task until the server restarts.

The program acts under the accounts of the server, and every account needs an address with an `@` for that. Every deploy applies [address.sql](./files/sql/account/address.sql): an account with another address gets `account-<id>@localhost.invalid`, and from then on the database takes no address without an `@`. The name of the break-glass administrator MUST NOT hold an `@`.

A member of a workspace writes the message of a task freely, so the message alone proves nothing: whoever follows a task also compares the project, the template and the account of the new task with those of the old one.

Every restart of the server ends the running tasks of all customers.
A deploy restarts it only when the image, the configuration or one of the three mounted programs ([start_server.py](./files/python/start_server.py), [unfinished_tasks.py](./files/python/unfinished_tasks.py) and [waiting_orders.py](./files/python/waiting_orders.py)) changed, so choose the hour of such a deploy.

## Room for workspaces

A workspace that is opened adds two containers and two networks to the stack host, whether its customer works or not.
Measured on Docker 29.10 with idle runners:

| Workspaces | Memory of the host | Networks | CPU of Semaphore |
| --- | --- | --- | --- |
| 14 | 0.4 GiB | 33 | 0.2 % |
| 30 | 0.9 GiB | 65 | 0.1 % |
| 60 | 2.0 GiB | 125 | 0.5 % |
| 100 | 3.4 GiB | 205 | 1.2 % |

What ends the number, in the order it is met:

- **Networks:** a daemon without `default-address-pools` hands out 31 networks in all, so it ends at 14 workspaces beside two other projects. The deploy writes `NETWORK_DOCKER_ADDRESS_POOLS` ([08_networks.yml](../../group_vars/all/08_networks.yml)) into `daemon.json`, which holds 4096 networks, enough for about 2000 workspaces.
- **Memory:** about 35 MiB for an idle workspace. A running task takes up to `runner.mem_limit`, so the tasks that run at the same time decide, not the number of customers.
- **UIDs:** every runner holds one UID from 64200 to 65533, so 1334 workspaces fit.

`services.semaphore.workspaces` of [meta/services.yml](./meta/services.yml) holds the values an inventory changes:

- `limit`: how many workspaces the server takes.
- `reserve.memory` and `reserve.disk`: what stays free on the stack host. A new workspace is refused below it. The memory is what a new program could still take (`MemAvailable`), and the shipped reserve is one runner at its `mem_limit`. The more tasks run at the same time, the larger the reserve has to be: core refuses a new workspace, it does not hold back the tasks of the open ones.
- `runner`: `cpus`, `mem_reservation`, `mem_limit` and `pids_limit` of the runner of one workspace. Its home and task directory live in memory and count into `mem_limit`. The egress proxy takes the values of `services.egress`.

`workspace apply` checks all of this before any role creates something ([capacity.yml](./tasks/utils/workspace/capacity.yml)).
Running tasks take memory too, so an `apply` that is refused for memory may pass once they have ended.
Without room the task ends as `error` with the line `No room for ws-<id> on <host>:`, every reason and the value that ends it, and no other workspace is touched.
A workspace that is already open passes on a full server, whatever the limit and the reserve say, and `destroy` is never checked. A workspace is open when the host holds its UID or the database of Semaphore holds its runner ([open.sql](./files/sql/workspace/open.sql)). An open workspace that lost a network needs a free one in the address pools again.

The runner images of all workspaces on one core version share every layer but the last, which creates the account of the workspace.

## Restore

A restore takes one generation of [svc-bkp-volume-2-local](../svc-bkp-volume-2-local/README.md#backup-set) plus the inventory.
Semaphore's database dump is in the generation; its access key encryption key, the credential `access_key_encryption` of `meta/secrets.yml`, is only in the inventory.
Without that key every key stored in the database stays unreadable, so no workspace task clones its repository.

After the restore, `workspace apply` runs once for every workspace project and rebuilds the runner compose projects, token files and egress lists from the database and OpenBao.
The restored database names these workspaces as open, so neither the limit nor the reserve refuses one of them.

The deploy drill of `svc-bkp-volume-2-local` measures the restore time of this sequence in its workspace pass and logs it as `workspace drill: restore took <seconds>s`; the outage of every workspace lasts at least that long.
