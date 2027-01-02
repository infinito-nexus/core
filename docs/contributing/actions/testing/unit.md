# Unit Tests 🧪

This page covers unit testing requirements, framework, and structure.
Run unit tests with `make test-unit`.

## Framework 🧰

- You MUST use Python `unittest` as the test framework.
- Tests of one role MUST live in that role, sorted by language: `roles/<role>/tests/unit/<language>/`. Every other unit test MUST live under `tests/unit/`.
- Mirror the source tree: a file at `plugins/lookup/service.py` gets its tests at `tests/unit/python/plugins/lookup/test_service.py`, and a file at `roles/<role>/files/python/sync.py` at `roles/<role>/tests/unit/python/files/test_sync.py`.

## Requirements 📋

- You MUST add or update unit tests for every `*.py` file you touch.
- Each test MUST cover one isolated behavior. Do not test multiple concerns in a single test method.
- You MUST NOT write a test that repeats a value or a text of a file, such as a version, a limit or a list of roles. It fails on every intended change and finds no bug. Render, parse or run the file and assert what follows from it.
  - Bad: `assertEqual(services["db"]["mem_limit"], "2g")`.
  - Good: render the template with a user name that holds a quote, and assert that the parsed result still holds that one user.
- You MAY repeat a value only when a wrong one breaks something that no deploy and no other test notices, such as a backup without its keys. The test SHOULD say what breaks.
- Each test MUST fail when the behavior it covers changes.
- You SHOULD name test methods after the behavior they verify, not the function name alone (e.g. `test_needed_false_when_disabled`).
- You SHOULD cover edge cases: empty inputs, missing keys, and boundary values, not only the happy path.
- You MAY use `unittest.mock` to isolate the unit under test from Ansible internals or external state.

## How to Create 🛠️

1. Identify the module under test (e.g. `plugins/lookup/service.py`).
2. Create the matching test file under `tests/unit/`, or under `roles/<role>/tests/unit/` for a file of one role, if it does not exist.
3. Subclass `unittest.TestCase`.
4. Write one method per behavior. Build hypotheses before writing assertions.
5. Run `make test-unit` and verify all tests pass.

## Running Specific Tests 🏃

Use `INFINITO_TEST_PATTERN` to scope the test run to a single file or a glob:

```bash
# Run a single test file
make test-unit INFINITO_TEST_PATTERN=test_my_module.py

# Run all files matching a prefix
make test-unit INFINITO_TEST_PATTERN=test_applications*.py
```
