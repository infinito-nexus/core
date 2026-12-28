# Deploy to a customer's cluster ☸️

Use this guide when the apps should run on a Kubernetes cluster that already exists. It is for the administrator of that cluster. You know Kubernetes, but you do not need to know Infinito.Nexus.

One host outside the cluster does the deploy, called the deploying host below.
It talks only to the API of the cluster, and nobody needs access to your servers.
Use a host of its own for it. The deploy upgrades the packages of that host. It installs Docker there to build images, wrapper scripts, timers of systemd and a `kubectl` that uses the deploy account.
It stops when `/usr/local/bin/kubectl` already belongs to somebody else, so work on the cluster from another host.

These things stay in the cluster:

- the apps, each in a namespace of its own
- the namespace `infinito-check`, where the deploy tries the cluster with small pods and deletes them again
- the namespace `infinito-deploy` with the deploy account, and the rights of that account

## Which apps run on Kubernetes 📦

The switch `modes.kubernetes.enabled` in the `meta/services.yml` of an app shows whether it runs there. Do not set it yourself: an app that is not ready fails or loses data.
Every app without it still needs Compose or Swarm, and the deploy refuses an inventory that sends one of them to a cluster.

## Backups 💾

**The deploy does not back up your cluster yet.** No volume and no database of an app is saved by Infinito.Nexus on Kubernetes.
Back up the volumes with a tool of your cluster before you put data into an app that you cannot lose, and try the restore once.
The deploy refuses an inventory that names `svc-bkp-volume-2-local`, because that app saves the volumes of Docker only.

## What the cluster must provide 📋

The deploy checks this list before it changes anything in the cluster. First it reads the inventory, then it asks the cluster. Each of the two messages names everything that is missing, as far as it can be seen in one run.

| Topic | What is needed |
|---|---|
| Version | Kubernetes 1.35 or newer |
| Storage | A StorageClass for the volumes of the apps, either the default class or one you name |
| Network policies | A network plugin that enforces `NetworkPolicy`. The check tries it with two small pods |
| Names | Pods find each other by name. [Names in your cluster](#names-in-your-cluster-) says which clusters need a setting for it |
| Way in | A Service of type `LoadBalancer` gets an address |
| Public images | Every server can pull from the registries the apps name, such as Docker Hub. The check pulls `busybox` from there |
| Own registry | A container registry that the deploying host can push to and every server can pull from. Only needed for apps that build their own image |
| Pod Security | The admission of Pod Security is on, and each namespace of an app has the level `restricted`, so no app runs as root |
| Rights | The deploy account and the namespaces from this guide |

The deploying host itself loads its packages, public images and the program `kubectl` from `dl.k8s.io`.

The API does not show four things, so please check them yourself:

- **Encryption between servers:** Your network plugin MUST encrypt what pods on different servers send each other, for example with WireGuard. The apps talk to each other over plain HTTP, and passwords travel that way too. The deploy stops until you confirm it with `NETWORK_KUBERNETES_ENCRYPTED`.
- **Processes per pod:** Apps need up to 4096 processes in one pod. Compare this with `podPidsLimit` in the configuration of your kubelets.
- **Volumes of a lost server:** Your storage MUST release the volumes of a dead server by itself. Otherwise an app cannot start again on another server.
- **Age of logs:** The logs of web servers hold the addresses of visitors. Kubernetes limits their size and not their age, so your cluster decides how long they stay.

## Create the account 🔑

The account gets rights in two kinds of namespaces: those of its apps, and `infinito-check`.
There it creates and deletes objects, reads and writes Secrets, runs commands in a pod and reads its log.
In the whole cluster it may only read the storage classes.
It cannot create or change a namespace, read the Secrets of your system, or reach a server.

1. Create the account and its rights. Read [rights.yaml](../../roles/svc-k8s-api/files/rights.yaml) before you apply it. Apply it again after each update of Infinito.Nexus, because a new release can need another right:

   ```bash
   kubectl apply -f rights.yaml
   ```

2. Create a token. Your cluster may shorten its lifetime. After it ends, create a new one, store it in the inventory again and deploy:

   ```bash
   kubectl create token infinito-deploy --namespace infinito-deploy --duration 24h
   ```

3. Print the certificate authority of your cluster in base64:

   ```bash
   kubectl config view --raw --minify --flatten \
     --output 'jsonpath={.clusters[0].cluster.certificate-authority-data}'
   ```

4. Write an access file `access.yaml` that only you can read. It holds one cluster and one user:

   ```yaml
   apiVersion: v1
   kind: Config
   clusters:
     - name: customer
       cluster:
         server: https://api.cluster.example:6443
         certificate-authority-data: <certificate authority in base64>
   users:
     - name: infinito-deploy
       user:
         token: <the token>
   contexts:
     - name: customer
       context:
         cluster: customer
         user: infinito-deploy
   current-context: customer
   ```

## Fill the inventory 📝

The inventory is a folder that says which app runs where. The [Deploy Guide](deploy.md) describes it. Run the commands below where Infinito.Nexus is installed.

1. Create the inventory for the deploying host with the group `svc-k8s-api` and the group of each app. The groups `svc-k3s-member` and `svc-swarm-node` MUST stay empty:

   ```bash
   infinito administration inventory provision /etc/infinito.nexus/inventories/customer \
     --inventory-file /etc/infinito.nexus/inventories/customer/devices.yml \
     --host deploy.example \
     --vars-file inventories/<env>/default.yml \
     --include 'svc-k8s-api,svc-ai-tika'
   ```

   It also creates the file `.password`, which protects the secrets, and `host_vars/deploy.example.yml` with the variables of the host.

2. Change into that folder and encrypt the access file. The command reads it from its input, so the token appears in no process list:

   ```bash
   ansible-vault encrypt_string --vault-password-file .password --stdin-name access_file < access.yaml
   ```

3. Open `host_vars/deploy.example.yml`. It already has the key `applications`, and below it an empty `access_file`. Put the result in the place of the empty value, and keep everything else below `applications`:

   ```yaml
   applications:
     svc-k8s-api:
       secrets:
         credentials:
           access_file: !vault |
             ...
   ```

   Do the same with `registry_push` and `registry_pull` when your registry asks for a password. Each takes the content of a Docker `config.json`. The second one needs to read only. An app gets only the entry that opens its own images, and a file without such an entry is refused by name.

4. Add the settings of your cluster to the same file, each at the start of a line:

   ```yaml
   KUBERNETES_REGISTRY: registry.example/infinito
   KUBERNETES_STORAGE_CLASSES:
     replicated: fast
   NETWORK_KUBERNETES_POD_CIDR: 10.42.0.0/16
   NETWORK_KUBERNETES_SERVICE_CIDR: 10.43.0.0/16
   NETWORK_KUBERNETES_CLOSED_CIDRS:
     - 10.42.0.0/16
     - 10.43.0.0/16
     - 192.0.2.0/24
   ```

   - **`KUBERNETES_REGISTRY`:** The registry of the images an app builds itself. Leave it out when no app builds one.
   - **`KUBERNETES_STORAGE_CLASSES`:** The storage class of the volumes. Keep the word `replicated`, it stands for the volumes of all apps. Without this variable the volumes take the class that is the default one at the time of the first deploy.
   - **`NETWORK_KUBERNETES_POD_CIDR`:** The range of your pods.
   - **`NETWORK_KUBERNETES_SERVICE_CIDR`:** The range of your Services.
   - **`NETWORK_KUBERNETES_CLOSED_CIDRS`:** The ranges of your pods, Services and servers. No app reaches them as part of the internet. The deploy stops when the list leaves out the pods, the Services or a server that ran a pod of the check.
   - **`NETWORK_KUBERNETES_ENCRYPTED`:** Your word that the cluster encrypts the traffic between its servers. The example leaves it out on purpose: add it with the value `true` only after you checked the network plugin, because the deploy cannot see it. A cluster with a single server sends nothing between servers, so `true` is right there too.

### Names in your cluster 📛

Every app asks the name service of the cluster, and its network policies allow nothing else for names.
The deploy expects what most clusters have:

- The name service answers on the tenth address of the range of the Services.
- Its pods run in `kube-system` with the label `k8s-app: kube-dns` and listen on port 53.
- Every name ends in `cluster.local`.

A cluster that differs needs the matching variable beside those above.
The check looks up a name in the same way as an app does, and says which variable to look at.
This example shows the names of a cluster with OpenShift:

```yaml
NETWORK_KUBERNETES_DNS_RESOLVER: 172.30.0.10
NETWORK_KUBERNETES_DOMAIN: cluster.local
NETWORK_KUBERNETES_DNS_RULE:
  to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: openshift-dns
      podSelector:
        matchLabels:
          dns.operator.openshift.io/daemonset-dns: default
  ports:
    - port: 5353
      protocol: UDP
    - port: 5353
      protocol: TCP
```

`NETWORK_KUBERNETES_DNS_RULE` is one egress rule of a `NetworkPolicy`, with the port of the pod and not the one of the Service.
A name service that answers on an address of the server itself, such as NodeLocal DNSCache, takes an `ipBlock` with that address below `to`.

No deploy to OpenShift has been tried yet, and the names alone are not enough there. Its default rule `restricted-v2` [refuses the fixed user numbers](https://access.redhat.com/solutions/7069472) that every app has. The service accounts in the namespaces of the apps and in `infinito-check` need a rule that allows them, such as `nonroot-v2`.

## Deploy 🚀

1. Run the deploy as the [Deploy Guide](deploy.md) shows. This first run stops: it names the namespaces that are missing, and nothing was deployed. It also wrote them to `/etc/infinito/kubernetes/namespaces.yaml` on the deploying host.

2. Copy that file to where you administer the cluster. Only root can read its folder on the deploying host. Read the file, then create the namespaces:

   ```bash
   kubectl apply -f namespaces.yaml
   ```

3. Run the deploy again. When the cluster lacks something, the message lists it and nothing was deployed.

Repeat the three steps when an app is added.

A deploy that names single apps with `--id` MUST also name `svc-k8s-api`. Otherwise it skips the check and keeps the old token.

## Remove an app 🧺

The deploy account cannot delete a namespace. After you take an app out of the inventory, delete its namespace yourself. This deletes the data of the app. The first command lists every namespace of Infinito.Nexus:

```bash
kubectl get namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete namespace svc-ai-tika
```

## Remove everything 🧹

This deletes the apps and their data. Make a backup first, and look at the list before you delete:

```bash
kubectl get namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete namespaces --selector app.kubernetes.io/managed-by=infinito
kubectl delete -f rights.yaml
```

Then remove what lies outside the cluster:

- volumes that your StorageClass keeps after a claim is deleted (`reclaimPolicy: Retain`)
- the images in the registry
- on the deploying host, the directory `/etc/infinito/kubernetes` with the access file and the list of namespaces
- on the deploying host, the link `/usr/local/bin/kubectl` and the directory `/usr/local/lib/infinito/kubernetes` with the program
- on the deploying host, the directory `/opt/compose` with the rendered files of each app and its passwords
- on the deploying host, Docker with the images it built, the wrapper scripts in `/usr/bin`, such as `container` and `compose`, and the timers of systemd. Giving up the whole host is simpler

An issued token ends with its account.
