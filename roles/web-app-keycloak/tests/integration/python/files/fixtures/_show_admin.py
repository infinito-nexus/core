import json
import os
import sys
from pathlib import Path

from keycloak_admin import container_credentials

environ = Path("/proc") / os.environ["KC_PID"] / "environ"
print(json.dumps([*container_credentials(environ), sys.stdin.read()]))
