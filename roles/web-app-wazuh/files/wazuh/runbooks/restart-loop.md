# A container ends again and again

## What it means

One container ended five times within ten minutes, and the container engine keeps starting it again.
The application, or a part of it, does not work.

## How urgent it is

Look at it at once when visitors cannot use the application.
Otherwise look at it on the same day.

## Three checks

1. Open the application and see whether it answers.
2. Read the last lines of the container with `docker logs --tail 50 CONTAINER`.
3. Compare the time of the first end with the last deploy, the last update of the image and the free space of the disk.

## How to stop it

Repair what the last lines name, for example a missing database, a wrong setting or a full disk.
Go back to the version before when the loop began with an update.

## Known false alarms

A deploy that creates the containers of an application several times in a row.
A service that waits for its database and ends until it answers.
