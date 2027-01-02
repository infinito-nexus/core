const POLL_LIMIT = 50;

/**
 * Args:
 *   read: callback `expect.poll` asks for the value.
 *   options: its options; the message starts the error of a poll that never matches.
 *   matches: predicate the value must satisfy.
 */
async function pollUntil(read, { message }, matches) {
  let received;
  for (let attempt = 0; attempt < POLL_LIMIT; attempt += 1) {
    received = await read();
    if (matches(received)) return;
  }
  throw new Error(`${message}; received ${received}`);
}

/**
 * Returns: a stand-in for Playwright's `expect` whose polls repeat without waiting.
 */
function pollingExpect(value, message) {
  return {
    toBe: (wanted) => {
      if (value !== wanted) throw new Error(message);
    },
    toBeTruthy: () => {
      if (!value) throw new Error(message);
    },
  };
}
pollingExpect.poll = (read, options) => ({
  toBeGreaterThanOrEqual: (least) => pollUntil(read, options, (received) => received >= least),
  toContain: (part) => pollUntil(read, options, (received) => received.includes(part)),
});

module.exports = { pollingExpect };
