# A paid order becomes a draft of an invoice in ERPNext

Tickets are sold in Pretix, the books are kept in ERPNext.
Every paid order becomes a draft of an invoice with its lines, its tax and its number.
Nothing counts in the books before a person has read the draft and booked it.

## Switch it on

The sync is off.

1. Create one customer in ERPNext that stands for all buyers, "Ticket sales" for example.
2. Switch the sync on in the inventory, below `applications.web-app-pretix`:

   ```yaml
   services:
     nodered:
       syncs:
         pretix-erpnext:
           enabled: true
           since: "2027-01-01"
           customer: Ticket sales
   ```

3. Deploy Pretix again.
   The sync now only looks: the page of the runs in Node-RED lists the orders it would write a draft for.
4. Read the list, set `dry_run: false` for the sync, and deploy once more.

| Setting | Meaning |
|---|---|
| `since` | The first day that counts. An order goes over when its first payment came in on this day or later. |
| `customer` | The customer all drafts are written for. |
| `taxes` | The account in ERPNext for each rate of tax, without the abbreviation of the company at its end. |
| `unit` | The unit of the lines. |
| `organizer` | The short form of the organizer in Pretix. All of its events are read. |
| `dry_run` | `true` shows what would happen and changes nothing. |
| `interval_seconds` | The time between two runs. |

## What becomes a draft

| In Pretix | In ERPNext |
|---|---|
| Paid order | Draft of an invoice. It holds the products, the fees, the tax for each rate, the number of the order and a link to it. |
| Order that costs nothing, or is not paid yet | Nothing |
| Order in test mode | Nothing |
| Order whose first payment came before `since` | Nothing, also when it changes later |

The number stands in the field "Order in Pretix" and looks like `SUMMER-ABCDE`: the event, then the code of the order.
A free ticket inside a paid order is left out.

- The income goes to the account ERPNext uses by default for the company.
- The day of the invoice is the day a person books it.
- The invoice is not marked as paid. Which money arrived is entered in ERPNext as before.

## When an order changes

| The invoice | What changed in Pretix | What the sync does |
|---|---|---|
| Is still a draft | Anything | It writes a note on the draft. The draft itself stays as it is, because somebody may have worked on it. |
| Is booked | Something was taken away or cancelled | It writes a draft of a credit note for exactly that. |
| Is booked | Something was added, or money was paid back and all products stayed | It writes a note on the invoice. |
| Was deleted | Anything | Nothing in ERPNext. The run fails for this order once, so the page of the runs names it and a mail goes out. |

The number of the second step is `SUMMER-ABCDE/2`, of the third `SUMMER-ABCDE/3`, and so on.

These three need a person:

- **A draft with a note.** Correct the draft before you book it. The sync cannot see whether you did, so a later credit note covers only what was taken away after that note. Its text repeats the change that was only noted; compare the quantities before you book it.
- **A cancellation with a fee.** The credit note takes back the tickets, and its text names the fee that stays. ERPNext takes no positive line in a credit note, so the fee needs an invoice of its own.
- **A booked invoice that was corrected in ERPNext.** The corrected one keeps the number, and later changes go to it.

The same order never gets a second draft: before every write the sync looks for the number in ERPNext, also after a broken run or when its own memory is lost.
When its memory is lost, it compares what its documents hold with the order. If they differ, it writes one note on the invoice and leaves the rest to you, because a document does not tell the tax of each item. An item with the same price and another name counts as the same one then, as long as the tax agrees.

## When an order cannot go over

The page of the runs names the reason, and a mail goes out:

| Reason | What to do |
|---|---|
| The settings name no account for a tax | Add the rate to `taxes` and deploy. |
| An event sells in another currency than the books are kept in | Write this invoice by hand. |
| ERPNext refuses the draft | Create the customer, the unit or the account the message names. |

An order that did not go over is not forgotten. The sync tries it again once a day and sends one mail a day until it is in the books.

## Who can see what

No name, mail address, phone number or answer of a buyer leaves Pretix. The sync does not even ask for them.

The sync has an account of its own on both sides, and neither is an administrator:

- In Pretix the team `sync-erpnext` may read orders, and nothing else. An order in Pretix holds the data of its buyer, so the key of this team is as worthy of protection as the orders are.
- In ERPNext the role "Sync with Pretix" may read and create invoices, and look up the one customer and the accounts. It cannot book, change or delete anything. It can read all invoices of the company, because ERPNext has no narrower right that also finds an invoice by the number of the order.

Do not give the account in ERPNext further roles.
The deploy takes back rights somebody added to the team or to the role by hand.

The sync gives its role the rights with ERPNext's own rules for roles.
ERPNext copies its standard rights of these documents into the rules when the first one is added.
From then on an update of ERPNext changes these rights no longer by itself.

## Switch it off

1. Set `enabled: false` and deploy Pretix. The sync is gone.
2. Delete the token of the team `sync-erpnext` in Pretix, and disable the account `sync-pretix-erpnext` in ERPNext.

All drafts and invoices stay.
Switched on again, the sync goes on where it was and writes no order twice.
