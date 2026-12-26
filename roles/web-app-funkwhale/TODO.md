# To-dos

- `templates/compose.yml.j2` passes `FUNKWHALE_TYPESENSE_API_KEY` as `--api-key` in the `command` of the `typesense` service (compose profile `typesense`, always in swarm), so the key shows in the container argv and in `docker inspect`; options: hand it over as `TYPESENSE_API_KEY` through an env file, or drop the role-local sidecar since `templates/env.j2` wires no `TYPESENSE_*` variable and the api logs "Typesense is not activated".
