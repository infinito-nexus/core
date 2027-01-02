"use strict";

const post = (changes = {}) => ({
  uri: "https://microblog.example/users/press/statuses/1",
  url: "https://microblog.example/@press/1",
  platform: "mastodon",
  text: "Hello world",
  visibility: "public",
  tags: [],
  media: [],
  in_reply_to: "",
  reblog: false,
  spoiler: "",
  application: "",
  title: "",
  cursor: "1",
  ...changes,
});

const route = (changes = {}) => ({
  name: "press",
  source: { platform: "mastodon", base_url: "https://microblog.example", account: "press", token: "source-token" },
  filters: { visibility: ["public"], exclude_replies: true, exclude_reblogs: true, tags: [], media: "any" },
  targets: { accounts: ["x-press", "linkedin-press"] },
  mode: "auto",
  attribution: { default: "{text}\n\n{source_url}", x: "{text}" },
  ...changes,
});

const settingsOf = (routes, changes = {}) => ({
  platform: "mastodon",
  openpost: { url: "https://publish.example", token: "op-token", workspace: "workspace-1" },
  database: { host: "db", port: 5432, database: "openpost", user: "crossposter", password: "db-secret" },
  routes,
  route_names: routes.map(({ name }) => name),
  opt_out_tag: "nocrosspost",
  tor_suffix: ".onion",
  trusted: ["https://microblog.example"],
  retry: { max_attempts: 3, base_seconds: 30, cap_seconds: 3600 },
  recipients: ["press@example.org"],
  interval_seconds: 60,
  stale_seconds: 7200,
  dry_run: false,
  ...changes,
});

module.exports = { post, route, settingsOf };
