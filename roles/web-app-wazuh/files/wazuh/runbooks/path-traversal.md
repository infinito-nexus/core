# Path traversal attempt

## What it means

A visitor asked for a path that tries to leave its folder, for example `/../../etc/passwd`.
The front proxy recognized the pattern and wrote the class `traversal` behind the request.
An application that does not check such a path hands out files that belong to nobody outside.

## How urgent it is

Look at it on the same day.
Look at it at once when the answer was 200.

## Three checks

1. Open the line of the finding and read the status and the size of the answer: 400, 403 and 404 mean that nothing was handed out.
2. Send the same request yourself when the status was 200 and see whether the answer is a page of the application or a file.
3. Look for more requests from the same address, above all for paths with `.env`, `.git` or `passwd`.

## How to stop it

Update the application when it hands out a file.
Change every secret that stood in a file somebody could read.
Block the address when the attempts go on.

## Known false alarms

Programs that build a link from a relative path and do not shorten it, for example old themes or feed readers.
