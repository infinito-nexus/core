# 187 - Gitea Actions Runner

## User Story

As the operator of a platform that keeps its code in Gitea, I want one switch that runs the Actions of its repositories so that a push is built and tested and foreign code stays away from the host, the other apps and the secrets.

## Status

Proposal. An agent session took every decision below from the task text and the code. Nobody has confirmed them yet, and each can be undone.

## Background

`web-app-gitea` holds code, but nothing can build or test it there. `svc-runner` serves GitHub only. A runner executes code of strangers, so where the job runs matters more than how it starts.

| Way the project already has | Used by | What a job could reach |
| --- | --- | --- |
| Docker socket of the host | `svc-runner` | the host and every container on it |
| gVisor runtime (`runsc`), internal network and egress proxy | `svc-virt-kata`, `web-app-semaphore` | what the proxy lets through |
| Virtual machine (Kata, Incus) | `svc-virt-kata`, `svc-virt-incus` | its own machine; needs `/dev/kvm` on the host |

## Decisions

The agent session took all of them on 24 December 2026.

1. **Chosen: a Docker engine inside gVisor, on an internal network behind a proxy.**
   - The engine has its own kernel surface and its own images, so no job needs the Docker socket of the host.
   - The internal network has no route out. The proxy is the only container with a second leg.
   - The proxy closes every private range, the metadata addresses and every address of the host of Gitea, in swarm mode of every node.
   - It works on a host without `/dev/kvm`, such as a rented virtual server or a CI machine.
   - Both parts exist and are maintained: the runtime in `svc-virt-kata`, the network pattern in `web-app-semaphore`.
2. **Refused: the Docker socket of the host, as `svc-runner` uses it.**
   - A job with that socket starts a container that mounts the root of the host.
   - It can join the network of every app and read every environment file.
   - A filter in front of the socket must understand each option of each call, and one gap opens all.
   - `svc-runner` can live with it because its host exists for this one job.
   - A Gitea host carries the other apps of the platform as well.
3. **One switch and no new role.** `services.gitea.actions.enabled` is off. The runner has no use without Gitea, so it belongs to `web-app-gitea`.
4. **Limits.** Processor, memory and process limits sit on the engine, because gVisor does not enforce memory and processor limits of a container nested in it. The runner takes one job at a time, so the limits of the engine are the limits of the job. The runner ends a job after `timeout`, and `disk` caps what the engine may store.
5. **One pinned job image.** The container daemon of the host pulls it through the shared cache. The engine gets it as an archive and can pull nothing from outside.
6. **Every pull request from a fork waits.** Gitea lets `pull_request_target`, authors with one merged pull request and `workflow_run` followers of a held run through. A source patch closes all three.
7. **Off is written out.** Gitea turns Actions on when nothing is set, so the role writes `ENABLED=false`.
8. **Gitea keeps less.** A log stays for 90 days and an artifact for 14, in place of 365 and 90.

## Acceptance Criteria

The browser tests are in `roles/web-app-gitea/tests/e2e/playwright/test-actions.js`, the other tests in `roles/web-app-gitea/tests/integration/python/`.

- [ ] With the switch on, a pushed workflow ends green and its log line shows in Gitea (`administrator: a pushed workflow runs green and shows its log in Gitea`).
- [ ] A job that opens the Docker socket fails, while a control job in the same run reaches Gitea (`administrator: a job reaches Gitea but no Docker socket and no metadata address`).
- [ ] A job that opens the metadata address of a cloud fails, through the proxy and past it (same test).
- [ ] A job that opens the address of a container of another service fails (`administrator: a job reaches Gitea but no other app beside it`).
- [ ] A pull request from a foreign fork starts nothing until a maintainer allows it, for `pull_request` and for `pull_request_target` (`administrator: every pull request from a foreign fork starts nothing until it is allowed`).
- [ ] A held pull request starts no `workflow_run` workflow that follows it (same test).
- [ ] A second pull request of the same author waits again after the first one was merged (same test).
- [ ] A second deploy without a change recreates no container and registers no second runner, also when the host shows the bridges of the first one (`test_a_second_deploy_changes_nothing` in `test_actions_project.py`).
- [ ] A changed setting recreates only the containers that use it and keeps the registration (`test_a_change_restarts_only_its_service_and_keeps_the_registration`, same file).
- [ ] A new registration token restarts the runner alone, and a new public address restarts the proxy alone (`test_a_change_compose_cannot_see_restarts_the_service_it_belongs_to`, same file).
- [ ] Switching off removes the containers, the entry of the runner in Gitea and its files (`test_switching_off_removes_project_registration_and_files`, same file).
- [ ] No container of the project mounts a path of the host outside its own directory, or shares a namespace with the host (`test_a_job_cannot_leave_the_project`, same file).
- [ ] Only the proxy has a network with a way out (same test).
- [ ] Every container of the project has a limit for memory, processor and processes (same test).
- [ ] A job gets no privilege, no path of the engine and no Docker socket of the engine, and it has a time limit (`test_a_job_gets_no_way_to_the_engine_and_has_an_end`, same file).
- [ ] A removal that Gitea refuses fails the deploy and keeps the registration for the next one (`test_a_removal_that_gitea_refuses_fails_and_can_run_again`, same file).
- [ ] An engine that runs under the shared kernel fails the deploy and stops the project (`test_an_engine_under_the_shared_kernel_fails_the_deploy`, same file).
- [ ] The proxy refuses the subnet of every role (`test_the_proxy_refuses_every_network_of_the_platform`, same file).
- [ ] The proxy refuses the public addresses of a host, also one that no interface shows (`test_the_proxy_refuses_every_public_address_of_the_node`, same file).
- [ ] The proxy lets a job reach Gitea on its own port and public addresses on ports 80 and 443 only (`test_the_proxy_lets_a_job_reach_gitea_and_the_web_only`, same file).
- [ ] A deployment that never had the runner changes nothing with the switch off (`test_a_deployment_without_the_runner_stays_untouched`, same file).
- [ ] The engine hands out its keys only once it has the job image (`test_a_runner_gets_its_keys_only_once_the_job_image_is_there` in `files/actions/test_engine.py`).
- [ ] An engine that cannot load the job image ends and hands out no keys (`test_an_engine_without_the_job_image_ends_the_script`, same file).
- [ ] The runner takes no job while the engine has handed out no keys (`test_a_runner_takes_no_job_while_the_engine_has_handed_out_no_key` in `files/actions/test_ready.py`).
- [ ] The [README](../../roles/web-app-gitea/README.md) says what a job can reach and what it cannot.
