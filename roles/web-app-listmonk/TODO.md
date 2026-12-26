# To-dos

- `security.captcha` enables hCaptcha on the public subscription form whenever
  `CAPTCHA.HCAPTCHA` holds a key and a secret. Listmonk v6.2.0 labels hCaptcha
  deprecated (`frontend/src/views/settings/security.vue`) and offers ALTCHA,
  which needs no third-party keys. Decide whether the role should switch to
  ALTCHA, and whether a captcha on that form is wanted at all.
- Listmonk v6.2.0 maps no OIDC claim to a role (the `OIDCclaim` struct reads
  only `email`, `sub`, `name`, `preferred_username` and `picture`), so
  `files/sql/rbac_reconcile.sql` provisions and disables accounts at a deploy
  or on the `sys-ctl-mtn-rbac-sync` timer; the admission of a `manager` or
  `viewer` member is not covered by Playwright because a spec can trigger
  neither. `tests/integration/python/test_rbac_reconcile.py` covers the script,
  but only where a PostgreSQL server is installed. Options: a claim-to-role
  mapping upstream in `OIDCFinish`.
- Listmonk loads its settings only at the start. When a deploy stops between the
  settings write in `tasks/02_manager_ops.yml` and the `flush_handlers` behind
  `tasks/03_design.yml`, the next deploy finds nothing to change, notifies no
  recreate, and the settings stay unloaded, the OIDC sign-in included. Option:
  write `settings.updated_at` along with the value and compare it with the start
  time of the container.
- Add `tests/e2e/playwright/test-seaweedfs.js` now that the administrator persona
  runs. The only bucket-write surface is the admin Media view; the model is
  `roles/web-app-pixelfed/tests/e2e/playwright/test-seaweedfs.js`. The
  `# nocheck: seaweedfs-playwright` marker in `meta/services.yml` comes off with
  it.
- `services.listmonk.settings.logo_url` and `favicon_url` in `meta/services.yml` and the `DESIGN_*_URL` keys in
  `templates/playwright.env.j2` read `LISTMONK_DESIGN.urls` unguarded. The
  design lookup builds those URLs for every slot, while
  `roles/sys-front-inj-design/tasks/assets.yml` publishes the files only when
  `design.logo` is a string, so with the logo replacement switched off
  `app.logo_url` and `app.favicon_url` point at files that do not exist and the
  design spec asserts them anyway. Option: take the `fallback` for both keys
  unless `LISTMONK_DESIGN.logo is string`, render the URL keys empty in that
  case like the other roles, and skip the logo assertions on empty keys.
