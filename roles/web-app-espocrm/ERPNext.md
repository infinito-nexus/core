# A customer stands in EspoCRM and in ERPNext

Sales works in EspoCRM, the office writes invoices in ERPNext.
A company and its contacts exist once in both, and what one side changes shows up on the other within minutes.

## Switch it on

The sync is off.
Switch it on in the inventory, below `applications.web-app-espocrm`:

```yaml
services:
  nodered:
    syncs:
      erpnext-espocrm:
        enabled: true
```

Deploy EspoCRM again.
The sync now only looks: the page of the runs in Node-RED lists what it would join, create and change.
Read the list, clear up what it could not join, set `dry_run: false` for the sync, and deploy once more.

| Setting | Meaning |
|---|---|
| `types` | Types of accounts in EspoCRM that become customers, `[Customer]` for example. Empty means every account. |
| `dry_run` | `true` shows what would happen and changes nothing. |
| `interval_seconds` | The time between two runs. |

An entry that is joined already stays the same on both sides, whatever `types` says.

## What is synced

| EspoCRM | ERPNext | Fields |
|---|---|---|
| Account | Customer of the type Company or Partnership | Name, and from its main address street, town, state, postal code, country, phone and mail |
| Contact of the account | Contact of the customer | First name, last name, main phone number, main mail address |

- Bank data, prices, taxes and invoices stay in ERPNext. The account of the sync cannot read them.
- Further phone numbers, mail addresses and addresses stay where they are.
- A customer that is a private person, or is disabled, is not created in EspoCRM.
- A contact without a company is not synced, and one that moves to another company is not moved on the other side.

## How two entries become one

Only a number joins two entries, never a name.

1. **The number of the partner.** Both applications have a new field, "Number in ERPNext" and "Number in EspoCRM". The sync fills it in for everything it creates. To join two entries that exist already, write the ID of the one into the field of the other. One of the two fields is enough.
2. **The VAT number.** Two companies are joined when both have the same VAT number and nobody else has it.

The ID is the last part of the address when the entry is open in the browser.

## The list of unclear pairs

The page of the runs lists what a person has to decide:

| Line | What to do |
|---|---|
| Two entries look like the same one and share no number | The same company: enter the ID in one of the number fields. Two companies: write `new` into the number field of each one that shall be created on the other side. |
| Two entries are claimed by more than one number | Clear the numbers that are wrong. |
| A VAT number that is not theirs alone | Correct the VAT number, or enter the ID. |
| A number does not exist on the other side | Correct or clear it. |

Nothing is created or changed for these entries until then.

## Two people change the same customer

- Different fields: both changes are kept.
- The same field: the entry that was saved last wins. An application notes the time for the whole entry, not for each field. ERPNext keeps the address of a customer in an entry of its own, so the name and the address each have their own time there. Choosing another main address counts as a change of the address.
- When two entries are joined for the first time, a filled field fills an empty one. If both are filled, the entry saved last wins.

## A value the other side does not take

ERPNext keeps an address only with street, town and a country it knows.
EspoCRM keeps a phone number only with its country code, `+49 30 123456`.
The page of the runs names such a value, and everything else goes over.

## Something is deleted

The entry on the other side stays as it is, and the deleted one is not made again.
When the last address of a customer is deleted or disabled in ERPNext, EspoCRM keeps it. Only a change of it there makes a new one in ERPNext.
When the customer has another address, that one becomes the main address and goes to EspoCRM, with its phone number and mail address or without them.

To separate two entries that were joined by mistake, clear the number field on both sides.

## Who can see what

The sync has an account of its own on both sides, and neither is an administrator.
Each has one role that reads, creates and changes customers and their contacts, and deletes nothing.
In EspoCRM it sees only the fields named above.

Every person who may see all accounts in EspoCRM sees what comes from ERPNext, and the other way round.
The page of the runs shows the numbers of the entries and no phone number, mail address or name of a person.
ERPNext uses the name of a customer as its number, so names of companies do appear there.
A contact and a customer that is a private person appear with a short code instead.
When such a line names an entry of EspoCRM as well, that one tells who is meant.

The database of the sync keeps the numbers of joined entries, codes in the place of contacts and of all values.
The name of a private person stands there only when somebody joined that customer by its number.

The sync gives its role the rights with ERPNext's own rules for roles.
ERPNext copies its standard rights of customers, addresses and contacts into these rules when the first one is added.
From then on an update of ERPNext changes these rights no longer by itself.

## Switch it off

1. Set `enabled: false` and deploy EspoCRM. The sync is gone.
2. Disable the account `sync-erpnext-espocrm` in both applications.

All customers, contacts and numbers stay.
Switched on again, the sync goes on with the same pairs and makes no second entry.
