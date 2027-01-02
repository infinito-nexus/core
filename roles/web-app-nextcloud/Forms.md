# An answer to a form becomes a ticket or a contact

Somebody fills in a form of Nextcloud, and the answer has to reach the people who work in another application.
The sync makes a ticket in Zammad or a contact in EspoCRM out of every new answer to a form you choose.

| Sync | What an answer becomes | The form is shared with |
|---|---|---|
| `nextcloud-zammad` | A ticket in the group of Zammad you name | Sync Nextcloud and Zammad |
| `nextcloud-espocrm` | A contact in EspoCRM | Sync Nextcloud and EspoCRM |

Both are off, and each has a switch of its own.
A form nobody chose is never read.

## Switch it on

1. Write into the description of the form where the answers go, for example "Your answer becomes a ticket at our service desk."
2. Switch the sync on in the inventory, below `applications.web-app-nextcloud`, and name the form and its questions:

   ```yaml
   services:
     nodered:
       syncs:
         nextcloud-zammad:
           enabled: true
           forms:
             - owner: anna
               title: Ask our service desk
               notice: Your answer becomes a ticket at our service desk.
               limit_per_day: 50
               group: Users
               fields:
                 title: What is it about?
                 mail: Your mail address
                 text:
                   - Tell us more
                   - Which room is it?
   ```

3. Deploy Nextcloud again.
   It now has the account "Sync Nextcloud and Zammad".
4. Let the owner of the form share it with this account and allow it to view the responses.
5. Answer the form once.
   The sync only looks so far: the page of the runs in Node-RED lists the ticket it would open.
6. Set `dry_run: false` for the sync, and deploy once more.

| Setting of a form | Meaning |
|---|---|
| `owner` | The name of the account that owns the form, as the list of accounts in Nextcloud shows it. |
| `title` | The title of the form. |
| `notice` | The sentence about where the answers go. It has to stand in the description of the form word for word. |
| `limit_per_day` | How many answers of the form go over on one day. |
| `group` | The group of Zammad the tickets belong to. Only for Zammad. |
| `fields` | Which question fills which field. A question is named by its text or by its technical name. |

| Setting of the sync | Meaning |
|---|---|
| `dry_run` | `true` shows what would happen and changes nothing. |
| `interval_seconds` | The time between two runs. |

## Which fields there are

| Application | Needed | Possible |
|---|---|---|
| Zammad | `title`, `mail` | `text` |
| EspoCRM | `lastName`, `emailAddress` | `firstName`, `phoneNumber`, `description` |

`text` and `description` take a list of questions, every other field takes one.
All questions of the table stand in the ticket or the contact together with their answers, also those that fill a field.
A link leads back to the form.

## What becomes of an answer

| The answer | Zammad | EspoCRM |
|---|---|---|
| Names a mail address nobody has there | A ticket, and Zammad notes the address as a new customer | A new contact |
| Names a mail address that is known | A ticket of this customer | The contact stays as it is, and the answer stands in its stream |
| Names no usable mail address | A ticket of the account of the sync | A contact without a mail address |
| Names a phone number without its country code | It stands in the text | It stands in the description only |

- Zammad sends no automatic mail for these tickets, because nobody has checked the address.
- An answer goes over once. If somebody changes it in Nextcloud later, the ticket or the contact stays as it is.
- Deleting an answer in Nextcloud deletes nothing in the other application.

## Only what people were told

The sync begins when it first sees the sentence in the shared form.
Older answers stay in Nextcloud, because the people who gave them did not know where they go.
If the sentence disappears from the description, or the form is no longer shared with the account, the sync stops reading the form.
It begins again when it next sees the sentence, and every answer that had not gone over by then stays in Nextcloud for good.
The same happens to answers that still wait when Node-RED loses its database.

## Protection against a flood

A public form can be answered by anybody, as often as they like.

- Not more than `limit_per_day` answers of a form go over on one day, the oldest first.
- The rest waits in Nextcloud, and one mail a day says so. Delete the junk there before it goes over.
- With more than 2000 waiting answers the sync carries none of this form until somebody has cleaned up.
- A very long answer is cut. The whole text stays in Nextcloud.

## When something does not fit

The page of the runs names the reason, and a mail goes out:

| Message | What to do |
|---|---|
| The form is not shared with the account of the sync | Share it, or correct `owner` and `title`. |
| The form does not say in its description where the answers go | Write the sentence of `notice` into the description. |
| The form has no question of that name | Correct `fields`, or give the question its old text back. A technical name survives a new wording. |
| The form got more answers than allowed today | Look through the answers in Nextcloud. |
| The other application refuses an answer | Mend what the message names. The sync tries this answer again once a day. |

The answers wait in Nextcloud and go over as soon as the cause is mended.
Only answers given without the sentence of `notice` stay there, and those that had not gone over when the form was no longer shared.
With another `owner` or `title` in the settings the sync begins anew, so the answers given before stay there too.

## Who can see what

- The account in Nextcloud sees the forms that are shared with it, and nothing else. It has no room for files, and only an app password opens it.
- Everybody can share a form with this account. The sync reads only the forms of the settings, and it asks Nextcloud who owns a form.
- The account in Zammad can read and open tickets in the groups of the settings. It needs to read them to see whether an answer has a ticket already.
- The account in EspoCRM can read contacts and add new ones. It cannot change or delete any.
- Node-RED keeps the numbers of the answers it carried, and nothing a person wrote.

## Switch it off

1. Set `enabled: false` and deploy Nextcloud. The sync is gone.
2. Delete the account `sync-nextcloud-zammad` or `sync-nextcloud-espocrm` in both applications.

All tickets and contacts stay.
Switched on again, the sync goes on where it was and carries no answer twice.
