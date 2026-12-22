# Tests 🧪

Maintain the repository's test layout: `relocate` moves every single-role test from its old location under `tests/` or `roles/<role>/files/{playwright,test}/` to `roles/<role>/tests/<kind>/<language>/` and rewrites the references to the old directories ([layout.py](../../../utils/tests/layout.py)).

`python3 -m cli.contributing.tests.relocate` prints the plan: the files to move and the files that only name an old directory. With `--apply` it moves the files, stages the moves of tracked ones, and lists every file it edited; review the moves with `git status` and the edits, which stay unstaged, with `git diff`. It moves nothing while a target exists already or git lists unmerged files. A run that stopped halfway is finished by the next one; only the file it stopped at needs a look, since its climbs to the repository root may still be too short.
