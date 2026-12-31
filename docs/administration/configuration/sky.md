# Sky, Landscape and Weather 🌤️

Three libraries draw one calm background behind the designed apps: the sky, the landscape at the visitor's horizon and the current weather.
Each library lives in a repository of its own and brings a role that serves it from your own server.
Sky and landscape come with every checkout, the weather once you [add it](#add-the-weather-).

| Service key | Draws | Repository |
|---|---|---|
| `cosmos` | sun, moon, stars and the colour of the sky | [cosmos](https://github.com/kevinveenbirkenbach/cosmos) |
| `horizon` | the skyline of the place | [horizon](https://github.com/kevinveenbirkenbach/horizon) |
| `weather` | clouds, rain, snow, fog and wind | [weather](https://github.com/kevinveenbirkenbach/weather) |

## What Loads 📦

| Page | Sky | Landscape and weather |
|---|---|---|
| shows the sky (flavor `full`, page surface cleared) | yes | yes, once the page is usable |
| covers the sky with its own surface | yes | once the visitor explores the sky, until then only a script of 2 kB and its style sheet |
| flavor `colors` | the colours only | the same |
| no HTTPS, an onion address or a domain outside `DOMAIN_PRIMARY` | yes | no |

- Scripts and style sheets come from the address of the app itself, tiles and weather from your own subdomains `horizon.` and `weather.`.
  The content security policy of every page that can show them names these two addresses under `connect-src`, also while the page covers its sky.
- The visitor's browser never calls an outside service.
  Your server fetches the tiles from AWS Open Data and the weather from Open-Meteo or, inside Germany, from Bright Sky.
- The place comes from the sky: the visitor's choice in its panel, else the time zone of the browser, else `HOST_TIMEZONE`.
  Without a place, for example with `UTC` in both, there is no weather.
- Weather has no menu of its own.
  Its credit appears beside the open panel of the sky, which shows the credits of the sky and the landscape.
- A visitor who asks the system for less motion gets a still picture.

## Add the Weather ➕

- [official_roles.yml](../../../meta/official_roles.yml) does not list its role yet. Declare the role of its repository as [custom role](../deploy.md#custom-roles-) in the inventory.
- Run `make roles-pull inventory=<path>` and deploy the apps again.

Without a role its service key resolves to nothing, and the pages stay as they are.

## Switch It Off 🔌

Every switch is read from the design role first and from the app second.
Landscape and weather follow the sky: an app without the sky gets neither.

For every app, here landscape and weather while the sky stays:

```yaml
applications:
  web-svc-design:
    services:
      horizon:
        enabled: false
      weather:
        enabled: false
```

`services.cosmos.enabled: false` at the same place switches off all three.

For one app, here the weather of the documentation:

```yaml
applications:
  web-app-docs:
    services:
      weather:
        enabled: false
```

Deploy the apps again afterwards, because the switch is part of their page head and of their content security policy.
A visitor hides the skyline or the whole sky in the panel, which `Alt+Shift+C` opens.

## Many People behind One Address 🏢

One IPv4 address may ask for 640 tiles of the landscape in 24 hours, and a browser keeps a tile for one app only.
That is enough for about 40 to 70 changes between apps, for everybody behind the address together; afterwards the hills are flat until the time is over.
For the count the proxy keeps the address and a number in memory, not on disk and in no log; name this in your privacy notice.
For an office, raise `services.horizon.limits.household.day` of the role that brings the landscape and deploy that role again.
Its [repository](https://github.com/kevinveenbirkenbach/horizon) names the role and all its limits.

## Raise the Versions ⬆️

- **Pinned in [official_roles.yml](../../../meta/official_roles.yml)**: `python -m cli.contributing.update.custom_roles` moves each pin to the newest release and its commit, and the update workflow opens a pull request with the same change.
  Change `version` and `commit` together when you edit the file by hand; the pull refuses a tag that resolves to another commit.
- **Declared in the inventory**: raise `version` in the `source` of the role.
- Run `make roles-pull`, with `inventory=<path>` for a role the inventory adds, and deploy.
  The addresses of the files carry a new `?v=` value, so no browser keeps the old library.
- The role of the landscape serves the tiles only. The code that draws them is part of the sky, so a new look of the landscape arrives with a new version of `cosmos`.
- Run the browser tests of `web-svc-html` before you release.
  One variant has the sky, one has none; the checks for landscape and weather run where the two roles are deployed.

## Terms of the Providers ⚖️

- The address of Open-Meteo that works without a key is free for non-commercial use only.
  A commercial operator sets a provider and its key as the README of the weather role describes.
- The map view of the panel is off until a visitor chooses it and uses OpenStreetMap tiles, which your server fetches. Their policy asks heavy users for a tile server of their own.
