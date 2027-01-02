"use strict";

/**
 * @param {string} sync
 * @param {{key: string, revision: string, tries: number, error: string}[]} items whose last try failed and that no mail named yet
 * @param {{from: string, to: string}} addresses
 * @param {string[]} recipients of this sync, besides the operator
 * @returns {object} one message for the mail node, whatever the number of items
 */
function failedItems(sync, items, { from, to }, recipients) {
  const lines = items.map((item) => `- ${item.key}: ${item.error} (${item.tries} tries)`);
  return {
    from,
    to: [...new Set([to, ...recipients])].join(", "),
    topic: `Sync ${sync}: ${items.length} item(s) failed`,
    payload: ["The last try failed for:", "", ...lines].join("\n"),
    infinito: { sync, items: items.map(({ key, revision }) => ({ key, revision })) },
  };
}

module.exports = { failedItems };
