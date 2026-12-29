# Upgrade

## From 16.2.3, 17.0.0 and 18.0.0

These releases pin RabbitMQ 4.4, which refuses the queues the background worker of Taiga declares, so the worker never started.
Timeline entries, webhook calls and change notification mails piled up since then.
From this release on the worker runs and works through all of them at once, so mails and webhook calls about old changes can go out in one burst.
Do not purge the queue `tasks` to prevent that: the mails wait in the database, and the purge would only lose the timeline entries and webhook calls.
