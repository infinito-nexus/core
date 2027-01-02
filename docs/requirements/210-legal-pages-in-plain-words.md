# 210 - Legal Pages in Plain Words

## User Story

Today imprint, privacy notice and licences are long texts without order, and a visitor gives up before finding the answer. After this change each page starts with a short version in plain words, the same tabs stand on top of all of them, and the language can be switched.

As a visitor without legal knowledge, I want to understand in a minute who runs the site and what happens to my data, so that I can decide whether I trust it.

## Decisions (operator-confirmed 2026-12-30; do not re-litigate)

1. **Own pages, same tabs.** Imprint, privacy notice, cookies and licences stay pages of their own and share one row of tabs. Rejected: one long page.
2. **Short version first.** Every page begins with a summary in plain words; the full text follows and is the one that counts.
3. **Two languages.** German and English, chosen by a switch on the page.
4. **Licence texts.** Their links open in a new tab.
5. **Not waiting for a lawyer.** The privacy notice is in place before a lawyer has read it, and says so.
6. **Cookie question.** It is a bar fixed to the lower edge, above the menu, never a window in the middle.

It extends [162](162-legal-framework.md).

## Approach

```mermaid
flowchart TD
    subgraph A["🛠️ A · Pages"]
        A1["📄 Tabs, summary, language switch"] --> A2{"🧪 Tests green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    subgraph B["🍪 B · Cookie bar"]
        B1["📏 Bar at the lower edge"] --> B2{"🧪 Installations green?"}
        B2 -- "🔴 no: fix" --> B1
    end
    A2 -- "🟢 yes" --> C1{"💬 Operator feedback on pictures?"}
    B2 -- "🟢 yes" --> C1
    C1 -- "✏️ changes" --> A1
    C1 -- "👍 fits" --> D1["🏁 Merge"]
```

## Acceptance Criteria

### Pages

- [ ] Each legal page shows the same tabs in the same order and marks the current one with `aria-current`.
- [ ] Each page starts with its summary, and a link leads from the summary to the full text.
- [ ] The switch changes the whole page between German and English, and the choice holds on the next legal page.
- [ ] Every link to a licence text carries `target="_blank"` and `rel="noopener"`.
- [ ] As long as no lawyer has approved the privacy notice, the page says so.

### Cookie bar

- [ ] The question lies at the lower edge, covers no part of the menu and keeps the menu usable at a height of 400 pixels.
- [ ] Refusing takes as many clicks as agreeing.

### Tests

- **Unit**:
  - [ ] The builder renders tabs, summary and full text of every page in both languages.
- **Integration**:
  - [ ] Every page of a full configuration renders without a missing translation.
- **E2E**:
  - [ ] The legal check of each app reaches its page on every network, and the page opens in both languages.
