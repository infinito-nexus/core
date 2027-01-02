# 209 - Dashboard with Three Views

## User Story

Today the dashboard is a plain list of cards that looks the same for everyone. After this change it opens as a lively wall of tiles in the colours of the brand, and each visitor can choose a calm view or a personal workplace instead.

As a person who starts the day on the dashboard, I want to choose the view that fits me, so that I find my apps at a glance and like to be there.

## Decisions (operator-confirmed 2026-12-30; do not re-litigate)

1. **Three views.** Tile wall by default; the calm view and the personal workplace can be chosen. Rejected: one fixed view.
2. **Upstream first.** The views are built in port-ui; the motion and colours of the brand live on the side of the platform.
3. **Motion.** Cards glide in while scrolling and answer to the mouse; symbols and boxes are tinted, not in one flat colour.
4. **Frame.** An app shown inside the dashboard leaves out its own head, foot and sky.
5. **Settings.** Every switch stands in `meta/services.yml`; `vars/main.yml` only maps it.

It builds on [077](077-dashboard-folders-search-and-app-status.md).

## Approach

```mermaid
flowchart TD
    subgraph A["🧩 A · port-ui"]
        A1["🧱 Three views and a switch"] --> A2{"🧪 Browser tests green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes, released" --> B1
    subgraph B["🛠️ B · Role"]
        B1["🎨 Brand motion and tinting"] --> B2{"🧪 Installation green?"}
        B2 -- "🔴 no: fix" --> B1
    end
    B2 -- "🟢 yes" --> C1{"💬 Operator feedback on pictures?"}
    C1 -- "✏️ changes" --> B1
    C1 -- "👍 fits" --> D1["🏁 Merge"]
```

## Acceptance Criteria

### Views

- [ ] A first visit opens the tile wall; the choice of another view holds after a reload.
- [ ] Each view reaches every app of the configuration by mouse and by keyboard.
- [ ] `meta/services.yml` names the default view, and an unknown value stops the deploy with its name.

### Motion

- [ ] A card glides in once when it scrolls into view and keeps its full opacity afterwards.
- [ ] Under `prefers-reduced-motion: reduce` no card moves.

### Frame

- [ ] An own site opened inside the dashboard shows no second head, no foot and no sky.

### Tests

- **Unit**:
  - [ ] The configuration template renders each view and refuses an unknown one.
- **Integration**: n/a: the role has no second service that takes part in the views.
- **E2E**:
  - [ ] The role's spec opens the three views in light and in dark, at 390 and at 1440 pixels width, and nothing scrolls sideways.
