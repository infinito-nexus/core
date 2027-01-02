"""Tell what the script around the real program handed over.

Env:
    WORKSPACES: the list the script checked.
    KC_CLIENT_SECRET_FILE: the file it wrote the client secret to.
    HANDED_OVER: where the copy of that file goes, with its mode.
"""

import os
import shutil

shutil.copy2(os.environ["KC_CLIENT_SECRET_FILE"], os.environ["HANDED_OVER"])
print(os.environ["WORKSPACES"])
print("KC_CLIENT_SECRET" in os.environ)
