# Application Settings ⚙️

Values an operator tunes per application live in the entity's entry of `roles/<role>/meta/services.yml`, never as literals in `templates/*.j2`, `templates/env.j2` or `tasks/*.yml`. A template reads them through one constant in `vars/main.yml` (`lookup('config', application_id, 'services.<entity>.<key>')`), so the value has one source and an inventory override under `applications.<app>.services.<entity>.<key>` reaches every consumer.

## Keys 🔑

| Key | Type | Meaning |
|---|---|---|
| `upload.max_size` | size string | Largest request body the application accepts. The shared proxy sets `client_max_body_size` from it (`100m` when the entity declares none); the application's own nginx, PHP and upload limits read the same key. |
| `upload.<name>_max_size` | size string | An application-specific size limit (photo, avatar, account quota, single file). MUST NOT exceed `upload.max_size` unless that is `0`. |
| `quota.<name>_size` | size string | A cumulative storage quota (all uploads of one account), which may exceed `upload.max_size`. |
| `registration_open` | boolean | Whether anyone may create a local account. Roles ship `true`; the constant in `vars/main.yml` ANDs it with `not services.sso.enabled`, so with single sign-on every account is created through it and local sign-up stays closed. `false` closes local sign-up without single sign-on too. Flags that let single sign-on create the account on first login stay outside this key. |
| `log_level` | string | Log level in normal operation, usually `info`. The constant in `vars/main.yml` switches to `debug` when `MODE_DEBUG` is on, and maps the value to the application's own vocabulary (case, numeric levels). |
| `telemetry` | boolean | Whether the application may send usage data to its vendor. Every role ships `false`. |
| `workers.<pool>` | integer | Processes or threads of one worker pool (`web`, `backend`, ...). |
| `timeouts.<name>` | duration or seconds | A wait or timeout the application or its bootstrap uses; the key name carries the unit when the consumer needs one (`install_seconds`). |
| `database_pool` | mapping | Connection pool of the application's database client: `max_open`, `max_idle`, `max_lifetime`. |

## Size strings 📏

A size is written as nginx writes it: a number with an optional `K`, `M` or `G` suffix (`512M`, `10G`), and `0` for no limit. A consumer that needs a number converts with Ansible's `human_to_bytes` filter, and divides by `1024` for kilobytes:

```yaml
PIXELFED_UPLOAD_MAX_SIZE: "{{ lookup('config', application_id, 'services.pixelfed.upload.max_size') }}"
PIXELFED_PHOTO_MAX_KB: "{{ (lookup('config', application_id, 'services.pixelfed.upload.photo_max_size') | human_to_bytes) // 1024 }}"
```

## Proxy 🌐

[sys-stk-front-proxy](../../../../../roles/sys-stk-front-proxy/tasks/vhost.yml) reads `upload.max_size` of the service it fronts (`proxy_service_key`, else the role's entity) and passes it to the shared location templates of [sys-svc-proxy](../../../../../roles/sys-svc-proxy/templates/location/html.conf.j2). A role sets no `webserver_client_max_body_size` of its own; see [test_no_leaky_proxy_role_vars.py](../../../../../tests/lint/ansible/roles/test_no_leaky_proxy_role_vars.py) for why a play-wide override breaks other roles.
