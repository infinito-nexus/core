import os
import subprocess

subprocess.run(
    [
        os.environ["RBAC_SYNC_CONTAINER_BIN"],
        "exec",
        os.environ["RBAC_SYNC_CID"],
        "echo",
        "reached the pod",
    ],
    check=True,
)
