# SQL injection attempt

## What it means

A visitor sent the application a request that holds a piece of SQL, for example `' or 1=1`.
The front proxy recognized the pattern and wrote the class `sqli` behind the request.
The finding says that somebody tried it, not that it worked.

## How urgent it is

Look at it on the same day.
Look at it at once when many requests from one address were answered with 200, or when the application reports database errors at the same time.

## Three checks

1. Open the line of the finding and read path, status and address: a scanner tries many paths in a row and mostly gets 400, 403 or 404.
2. Filter the stored lines by the same `service.name` and the same time and look for database errors or for answers that are much larger than usual.
3. Look up the version of the application and whether a known hole fits the path that was asked for.

## How to stop it

Block the address at the firewall when the attempts go on.
Update the application when a known hole fits.
When a request did reach the database, take the application offline, keep its lines and its database as they are, and change the passwords it stores.

## Known false alarms

Forms and search fields into which somebody writes SQL on purpose, for example in Matomo, phpMyAdmin or a wiki page about databases.
