# TODO

- Retention: CryptPad moves a destroyed document to `data/archive` and removes nothing by itself, so the volume `cryptpad_data` only grows. Somebody has to choose the times first. Options:
  - Set `disableIntegratedEviction: false`, `inactiveTime` and `archiveRetentionTime` in `files/javascript/config.js`. Then the server cleans up every day. It also archives documents that no account keeps and nobody opened for that time.
  - Run only upstream's `scripts/evict-archived.js` from a timer. Then only destroyed documents go away.
- Administrators: the group `administrator` opens the administration page, but the right inside CryptPad is a public key that somebody adds by hand. The plugin hands no group to the server. Options: wait until upstream maps groups.
