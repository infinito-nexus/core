# Tests 🧪

Maintain the repository's test layout: `relocate` moves every single-role test from its old location under `tests/` or `roles/<role>/files/{playwright,test}/` to `roles/<role>/tests/<kind>/<language>/` and rewrites the references to the old directories ([layout.py](../../../utils/tests/layout.py)).
