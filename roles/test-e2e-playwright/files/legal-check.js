"use strict";

const ENTRY_ROUTES = ["selector", "redirect", "setting"];

/**
 * @param {string} pattern a declared name, `*` matching any run of characters
 * @returns {RegExp} the anchored expression of the pattern
 */
function patternExpression(pattern) {
  const escaped = String(pattern).replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return new RegExp(`^${escaped}$`);
}

/**
 * @param {{name: string, kind: string}} item an observed cookie or storage key
 * @param {Array<{name: string, kind: string}>} declared the declared storage
 * @returns {Array<object>} the declarations of the same kind whose name or pattern matches
 */
function matching(item, declared) {
  return declared.filter((entry) => entry.kind === item.kind && patternExpression(entry.name).test(item.name));
}

/**
 * @param {Array<{name: string, kind: string}>} observed cookies and storage keys the browser holds
 * @param {Array<{name: string, kind: string}>} declared the storage of the role, its shared services and the legal role
 * @returns {string[]} `<kind> <name>` of every observed item no declaration covers, sorted
 */
function undeclared(observed, declared) {
  return observed
    .filter((item) => matching(item, declared).length === 0)
    .map((item) => `${item.kind} ${item.name}`)
    .sort();
}

/**
 * @param {Array<{name: string, kind: string}>} observed what the browser holds before any consent
 * @param {Array<{name: string, kind: string, category: string}>} declared the declared storage
 * @param {string[]} consent the categories that need consent
 * @returns {string[]} `<kind> <name> (<category>)` of every observed item declared only under a category that needs consent, sorted
 */
function setBeforeConsent(observed, declared, consent) {
  return observed
    .map((item) => ({ item, found: matching(item, declared) }))
    .filter(({ found }) => found.length > 0 && found.every((entry) => consent.includes(entry.category)))
    .map(({ item, found }) => `${item.kind} ${item.name} (${found[0].category})`)
    .sort();
}

/**
 * @param {string} route the declared native entry route
 * @returns {boolean} whether the native entry check runs for the route
 */
function checksNativeEntry(route) {
  return ENTRY_ROUTES.includes(route);
}

/**
 * @param {string} url an address the page links or navigated to
 * @param {Array<{topic: string, url: string}>} entries the generated pages
 * @returns {string} the topic of the generated page `url` leads to, empty for none
 */
function generatedTopic(url, entries) {
  let target;
  try {
    target = new URL(url);
  } catch {
    return "";
  }
  const hit = entries.find((entry) => {
    const page = new URL(entry.url);
    return page.origin === target.origin && page.pathname === target.pathname;
  });
  return hit ? hit.topic : "";
}

module.exports = {
  ENTRY_ROUTES,
  checksNativeEntry,
  generatedTopic,
  patternExpression,
  setBeforeConsent,
  undeclared,
};
