/**
 * Args:
 *   apps: answer of Nod to GET /api/apps.
 *   slug: app to look for.
 *
 * Returns:
 *   the accounts of that app, without the entry of the catalogue that Nod lists
 *   beside them for every app it connects to directly.
 */
function accountsOf(apps, slug) {
  return apps.filter((app) => app.slug === slug && !app.direct);
}

module.exports = { accountsOf };
