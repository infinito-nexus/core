"""Print the root of a YAML file as JSON in a process that cannot parse YAML.

Args:
    1: the file.
"""

from __future__ import annotations

import json
import sys

import yaml

from utils.cache.yaml import load_yaml_any

yaml.load_all = None
print(json.dumps(load_yaml_any(sys.argv[1])))
