# A container ran out of memory

## What it means

A process of the container wanted more memory than the container may use, and the kernel ended it.
The application may have lost the work it was doing at that moment.

## How urgent it is

Look at it on the same day.
Look at it at once when it happens again within an hour or when the application does not answer.

## Three checks

1. Open the application and see whether it answers.
2. Read the memory the container uses now with `docker stats --no-stream CONTAINER` and compare it with its limit.
3. Look at the requests just before the finding: many large uploads or exports explain a peak, a slow rise over days points to a leak.

## How to stop it

Raise `mem_limit` of the service in the inventory and deploy the role when the application needs more.
Restart the container when a leak is the cause, and update the application.
Block the address when one visitor caused the peak.

## Known false alarms

A single import or export that was larger than usual and has ended since.
