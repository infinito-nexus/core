# 213 - A Local Lab with One Command

## User Story

Today a local test system with several apps is put together by hand, and nobody knows afterwards which state it shows. After this change one file names the apps and one command brings the system to the newest state without losing its data.

As a person who judges a change by looking at it, I want a local system that always shows the newest state, so that I see the result before it is merged.

## Decisions (operator-confirmed 2026-12-26 to 2026-12-30; do not re-litigate)

1. **Update, never rebuild.** The lab is updated in place and keeps its data. Rejected: a fresh system per change.
2. **One file.** A lab file names the apps, their sources and what stays out of the tests.
3. **Sign-in in the hand-over.** Whoever shows a page of the lab names the example login beside it, for pages of the lab only.
4. **Start pictures.** The browser tests keep one picture of the start page per app.

## Approach

```mermaid
flowchart TD
    subgraph A["🛠️ A · Command"]
        A1["📋 Lab file"] --> A2["⚙️ One command: update, test, pictures"]
        A2 --> A3{"🧪 Tests green?"}
        A3 -- "🔴 no: fix" --> A2
    end
    A3 -- "🟢 yes" --> B1["🖼️ One start picture per app"]
    B1 --> B2{"💬 Operator feedback?"}
    B2 -- "✏️ changes" --> A1
    B2 -- "👍 fits" --> D1["🏁 Merge"]
```

## Acceptance Criteria

### Command

- [ ] One `make` target takes a lab file and brings a running lab to the state it names.
- [ ] A second run with the same file changes nothing and keeps a file that a person uploaded in between.
- [ ] An app that the file names but the checkout does not know stops the run before anything is installed.
- [ ] The run ends with the address of every app and its commit.

### Pictures

- [ ] The report of a green run holds one picture of the start page per app, and none of a page behind a sign-in of a real person.

### Tests

- **Unit**:
  - [ ] The command builds the calls for a new and for a running lab and refuses an unknown app.
- **Integration**: n/a: the command only calls targets that have their own tests.
- **E2E**:
  - [ ] A browser test with the switch for start pictures leaves exactly one picture per app.
