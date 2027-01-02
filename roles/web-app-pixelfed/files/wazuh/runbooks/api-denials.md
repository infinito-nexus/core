# The Pixelfed API refuses one address again and again

## What it means

The API of Pixelfed answered one address with 401 or 403 twenty times within a minute.
A program either uses a token that is no longer valid or tries what it may do.

## How urgent it is

Look at it on the same day.

## Three checks

1. Filter the stored lines by the `source.address` of the alert and read the paths: one path again and again points to a program with an old token, many paths point to a search for holes.
2. Read the `User-Agent` of the requests: the apps for Pixelfed name themselves.
3. Look for other findings from the same address.

## How to stop it

Ask the person to sign in again in the app when a known app is the cause.
Block the address when it tries out many paths.

## Known false alarms

An app on a phone after its token was revoked or its password was changed.
