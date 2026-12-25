# 164 - Fewer and Faster Tests

## User Story

Every change to the platform waits about 19 minutes for more than 27,000 tests before its first test deploy starts, although 563 of them take 82 % of that time. This requirement makes the slow tests fast, and lists the ones that prove nothing any more so that the operator decides once which of them go. After that every fix reaches the servers sooner, every agent needs less of the shared machines, and no behaviour loses its protection.

As the operator, I want slow tests made fast and tests that cannot find a bug removed, so that the checks protect the platform without holding it up.

## Context (2026-12-22)

- CI run 51056664697 ran 21944 unit, 3282 integration, 2209 lint and 53 external tests. The integration job took 19 minutes, the lint job 16, the unit job 8; no deploy starts before all of them are green.
- 563 test methods run 5 seconds or longer (unit 87, integration 318, lint 158) and take 82 % of the 22,719 test seconds. The 20,087 methods below 0.05 seconds take 0.7 % together, so deleting fast tests saves no time.
- About 535 methods only read repository files and compare them, 5 seconds in total. In a sample of 22 of them, 4 only repeated a text or a value.
- In the integration job the CPUs are fully busy, and three test classes, split into 15 parts, take 24 % of the test seconds. In the lint job one `ansible-lint` process runs for 797 of 810 seconds.
- [regression.md](../contributing/actions/testing/regression.md) forbids tests that only find a text. [unit.md](../contributing/actions/testing/unit.md) and [integration.md](../contributing/actions/testing/integration.md) still allow tests that pin a value of a non-executable file.
- [passledger](148-faster-and-more-specific-test-selection-with-passledger.md) skips unchanged tests in local runs only; CI runs every test. So a test that goes, or gets faster, helps both.

## Decisions

1. **A test that only finds a text or repeats a configuration value is deleted, never waived** (operator, 2026-12-01 and 2026-12-02). It fails on every intended change and on no bug.
2. **The audit covers the slow and the repeating tests, not all of them.** The other 26,000 methods cost almost no time.
3. **List first, delete after the operator's pick.** The audit changes no test.
4. **In doubt a test stays.** Scans for a forbidden pattern across many files, security checks and real logic on synthetic input always stay.
5. **Runtime alone is no reason to delete.** A slow test that proves something gets faster.

## Approach

```mermaid
flowchart TD
    A["⏱️ Seconds per test method from the CI reports"] --> B["🔎 Verdict for each slow or repeating test, with evidence"]
    B --> C["🥊 Fresh reviewers try to refute every verdict"]
    C --> D["🔨 Break the guarded code: does the named guard fail?"]
    D --> E{"🗳️ Operator picks what goes"}
    E -- "❌ keep" --> H["✅ Test stays"]
    E -- "🗑️ delete" --> F["✂️ Remove the tests and helpers only they used"]
    A --> S["🧮 Profile the integration and lint jobs"]
    S --> T["⚡ Five changes with the most saved time, measured before and after"]
    F --> G{"🚦 CI green, no behaviour unguarded?"}
    T --> G
    G -- "🔴 no: restore or fix" --> B
    G -- "🟢 yes" --> I["📏 Guidelines name the rule"]
```

## Acceptance Criteria

### Speed

- [ ] The integration job of a pull request ends in under 12 minutes and the lint job in under 10, on the same machine size and without an additional job.
- [ ] Each speed change has a before and an after from the same machine, at least 5 runs, with median and spread; a gain below 5 % is not merged.
- [ ] A speed change leaves the collected test ids of its suite unchanged, and a planted violation is still reported by the lint job.

### Audit

- [ ] Every test method of 5 seconds or longer has one verdict: parity with an old implementation, sweep over more roles than the code branches on, shared work, waiting time, duplicate or keep.
- [ ] Every method that only reads repository files and compares them has one verdict: text, value or keep.
- [ ] Every method listed for a change names its evidence and the test that still guards the behaviour, or says why the behaviour needs no test.
- [ ] For at least 20 listed methods of different files, breaking the guarded code makes the named guard fail.

### Deletion

- [ ] The operator picked what is deleted, and the pull request deletes exactly that, with the fixtures and helpers only those tests used.
- [ ] `passledger lint` is green without a larger `tests/unit/mirror-baseline.txt`.
- [ ] `unit.md` and `integration.md` forbid a test that repeats a configuration value and show one bad and one good example.
