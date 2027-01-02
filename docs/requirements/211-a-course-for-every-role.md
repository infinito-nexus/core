# 211 - A Course for Every Role

## User Story

Today somebody who wants to learn an app of the platform finds documentation, but no way to learn step by step and no proof of what was learned. After this change every role brings its own course, built from its documentation, and a passed course gives a badge.

As a person who works with the platform, I want to learn each app at my level and show what I can do, so that I and my employer can rely on it.

## Decisions (operator-confirmed 2026-12-28; do not re-litigate)

1. **One source.** The documentation holds the text; the course only refers to it. `meta/course.yml` of a role describes its course.
2. **Three levels, four paths.** Junior, Senior and Master, each for User, Administrator, Engineer and Consultant. Junior is free.
3. **Badges.** A passed course gives a badge.
4. **Videos.** They are rendered on the operator's computer and lie on PeerTube.
5. **Faults become tickets.** A scanner that finds a fault in a course opens a ticket in Zammad or OpenProject.
6. **Own team.** Courses are written by a cloud team of their own that is isolated from the platform.

## Approach

```mermaid
flowchart TD
    subgraph A["🧩 A · Base"]
        A1["📋 meta/course.yml and its check"] --> A2["🎓 Moodle builds the course"]
        A2 --> A3{"🧪 Tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🛠️ B · Content"]
        B1["📚 First roles, level Junior"] --> B2["🎬 Videos on PeerTube"]
        B2 --> B3{"🔎 Scanner finds a fault?"}
        B3 -- "🎫 ticket" --> B1
    end
    B3 -- "🟢 no" --> C1{"💬 Operator feedback?"}
    C1 -- "✏️ changes" --> B1
    C1 -- "👍 fits" --> D1["🏁 Next roles, next levels"]
```

## Acceptance Criteria

### Description

- [ ] A role with `meta/course.yml` gets one course per path and level it names; a role without that file gets none.
- [ ] A course that refers to a page or an anchor the documentation does not hold stops the build with both names.

### Learning

- [ ] A learner who is signed in to the platform opens the course without a second sign-in.
- [ ] A course of the level Junior opens without payment.
- [ ] A passed final quiz gives the badge of that level, a failed one gives none.

### Faults

- [ ] A broken link in a course opens exactly one ticket, also after a second scan.

### Tests

- **Unit**:
  - [ ] The check of `meta/course.yml` refuses an unknown path, an unknown level and a missing page.
- **Integration**:
  - [ ] The courses of every role that names one are built from the documentation of the same commit.
- **E2E**:
  - [ ] A test person passes one course in Moodle and holds its badge.
