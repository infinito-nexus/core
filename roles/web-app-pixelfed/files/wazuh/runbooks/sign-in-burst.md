# Many sign-in attempts at Pixelfed from one address

## What it means

One address sent the sign-in form of Pixelfed eight times within two minutes.
Pixelfed writes no line that says whether a sign-in worked, so the alert counts every attempt.

## How urgent it is

Look at it on the same day.
Look at it at once when the address uses Pixelfed normally afterwards, because then it probably got in.

## Three checks

1. Filter the stored lines by the `source.address` of the alert and look at what it asked for after the last attempt.
2. Look for a finding that Pixelfed slows a visitor down, which appears when the attempts go on.
3. Ask your users whether somebody shares that address and has trouble signing in.

## How to stop it

Block the address at the firewall.
When it got in, end the sessions of that account and give it a new password.

## Known false alarms

A person who tries several passwords in a row.
A school or an office where many people sign in at the same time through one address.
