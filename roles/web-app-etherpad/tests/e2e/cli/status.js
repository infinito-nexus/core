/**
 * Args:
 *   the address to ask.
 *
 * Env:
 *   HEADERS: one header per line, written as "name: value".
 */
const headers = process.env.HEADERS.split("\n")
  .filter(Boolean)
  .map((line) => [line.slice(0, line.indexOf(": ")), line.slice(line.indexOf(": ") + 2)]);

fetch(process.argv[2], { headers, signal: AbortSignal.timeout(30000) }).then((response) => console.log(response.status));
