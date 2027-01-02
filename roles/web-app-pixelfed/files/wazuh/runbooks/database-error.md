# The database refuses a statement of Pixelfed

## What it means

Laravel wrote a line with `SQLSTATE[…]`: the database did not accept a statement of Pixelfed.
A broken database, a migration that did not run or a tampered request can cause it.

## How urgent it is

Look at it on the same day.
Look at it at once when an SQL injection attempt was found at the same time.

## Three checks

1. Read the code in the brackets: `08…` and `HY000` mean that the database is not reachable, `42…` means that the statement does not fit the tables.
2. Filter the stored lines by `event.action: sqli` and the same time.
3. Look whether the last deploy finished and whether the migrations of Pixelfed ran.

## How to stop it

Start the database again when it is gone, and free space when its disk is full.
Run the migrations by deploying the role again when a column or table is missing.
Follow the page about SQL injection attempts when a visitor caused the error.

## Known false alarms

A few lines while a deploy restarts the database.
