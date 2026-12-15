from __future__ import annotations

import importlib

_pure = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.provision._fake_provision"
)
ACCOUNT_ID = _pure.ACCOUNT_ID
CHILD_TOKEN = _pure.CHILD_TOKEN
CREDENTIALS = _pure.CREDENTIALS
CUSTOMER_TOKEN = _pure.CUSTOMER_TOKEN
FILES = _pure.FILES
FakeKeystone = _pure.FakeKeystone
KEYSTONE_SUBJECT = _pure.KEYSTONE_SUBJECT
LOCK_ID = _pure.LOCK_ID
OUTPUTS = _pure.OUTPUTS
ROUTE53_KEYS = _pure.ROUTE53_KEYS
SCS_CREDENTIAL_ID = _pure.SCS_CREDENTIAL_ID
SCS_CREDENTIAL_SECRET = _pure.SCS_CREDENTIAL_SECRET
SNAPSHOT_RECORD = _pure.SNAPSHOT_RECORD
STATE_KEYS = _pure.STATE_KEYS
TOKEN = _pure.TOKEN
WORKSPACE = _pure.WORKSPACE
ZONE = _pure.ZONE
ZONE_TOKEN = _pure.ZONE_TOKEN
keystone_record = _pure.keystone_record
keystone_token = _pure.keystone_token
secret_parts = _pure.secret_parts
