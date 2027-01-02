# Cross-site scripting attempt

## What it means

A visitor sent the application a request that holds a script, for example `<script>` in a query.
The front proxy recognized the pattern and wrote the class `xss` behind the request.
If the application prints such a value without escaping it, the script runs in the browser of whoever opens the page.

## How urgent it is

Look at it on the same day.
Look at it at once when the request changed something, because the script then waits for the next visitor.

## Three checks

1. Open the line of the finding and read method, path, status and address: a `POST` that was answered with 200 matters more than a `GET` that got 404.
2. Open the page behind the path without being signed in and look at its source for the value.
3. Look for more findings from the same address, because scanners try several kinds of attacks in a row.

## How to stop it

Remove the stored value when the application kept one.
End the sessions of the people who opened the page since then.
Update the application, and block the address when the attempts go on.

## Known false alarms

Editors that save HTML, for example a WordPress page or a newsletter, and links that carry HTML in a parameter.
