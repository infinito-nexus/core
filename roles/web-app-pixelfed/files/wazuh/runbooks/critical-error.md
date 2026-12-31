# The Pixelfed code cannot go on

## What it means

Laravel, the framework of Pixelfed, wrote a line with the level `CRITICAL`, `ALERT` or `EMERGENCY`.
Pixelfed uses these levels when a part of it cannot go on, for example when a service it needs is gone.

## How urgent it is

Look at it on the same day.
Look at it at once when Pixelfed does not answer or when the line comes back every minute.

## Three checks

1. Open Pixelfed and sign in.
2. Read the line of the finding and the lines just before it: they name the part that failed.
3. Look whether the database and Redis of Pixelfed run.

## How to stop it

Repair or restart the service the line names.
Go back to the version before when the lines began with an update.

## Known false alarms

A single line while a deploy restarts the database or Redis.
