# 208 - Sky, Landscape and Weather behind Every App

## User Story

Today every app looks like a product of its own, and only a few show the live sky. After this change the same calm sky stands behind all of them, with the real landscape of the visitor and the real weather, and every text stays readable.

As a visitor of a deployment, I want one living background behind every app and behind the sign-in, so that all apps feel like one platform.

## Decisions (operator-confirmed 2026-12-26 to 2026-12-30; do not re-litigate)

1. **All apps.** Cosmos, horizon and weather stand behind every designed app, not only behind the own ones. A role opts out in its own `meta/services.yml`.
2. **Real landscape.** The skyline comes from elevation data, gently raised; it is never made up. Rejected: drawn hills where the land is flat.
3. **Quiet.** The sky is a background: soft fades, light that answers, clouds that drift. Nothing loops inside the page.
4. **Weather source.** Bright Sky only, and no menu entry for the weather.
5. **Sign-in.** The sign-in box is rounded and translucent, so the sky shows through.
6. **No place in a log.** No log of the platform names the place of a visitor.
7. **Free of the brand.** The three libraries carry no name and no colour of Infinito.Nexus.

It extends [100](100-cosmos-background.md), which describes the sky alone.

## Approach

```mermaid
flowchart TD
    subgraph A["🧩 A · Libraries"]
        A1["🏔️ horizon and 🌦️ weather as official roles"] --> A2{"🧪 Core's checks green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🛠️ B · Core"]
        B1["🌌 Head of every designed app"] --> B2{"🧪 Installations green?"}
        B2 -- "🔴 no: fix" --> B1
        B2 -- "🟢 yes" --> B3["🔑 Sign-in under the sky"]
    end
    B3 --> C1{"💬 Operator feedback on pictures?"}
    C1 -- "✏️ changes" --> B1
    C1 -- "👍 fits" --> D1["🏁 Merge"]
```

## Acceptance Criteria

### Background

- [ ] Every designed role that sets no opt-out carries the tags of cosmos, horizon and weather in its head.
- [ ] A role with `services.horizon.enabled: false` or `services.weather.enabled: false` carries no tag of that service.
- [ ] A deployment without the three roles renders every page byte-identical to before.
- [ ] Under `prefers-reduced-motion: reduce` nothing in the background moves.

### Sign-in

- [ ] The sign-in page shows the sky behind a rounded, translucent box, and its texts reach 4.5:1 by day, at dusk and at night.

### Privacy

- [ ] No access log and no error log of the deployment holds the path of an elevation tile, a map tile or a weather cell.

### Tests

- **Unit**:
  - [ ] The design lookup resolves the three companions for a silent, an enabling and a forbidding role.
- **Integration**:
  - [ ] The OpenResty test starts every vhost, finds one access line for each and no line for a tile.
- **E2E**:
  - [ ] The design specs of the listed roles pass with the sky on, in light and in dark.
