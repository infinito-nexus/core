"use strict";

const text = (value) => String(value ?? "").trim().replace(/\s+/g, " ");
const mail = (value) => text(value).toLowerCase();
const vat = (value) => text(value).toUpperCase().replace(/[^A-Z0-9]/g, "");

/** @returns {string} a number as + and digits; one that holds anything else stays as it is */
function phone(value) {
  const written = text(value);
  const number = written.replace(/\(0\)/g, "").replace(/[\s()./-]/g, "").replace(/^00/, "+");
  return /^\+?\d+$/.test(number) ? number : written;
}

/** @returns {string} the first line of a street and, below it, everything else in one line */
function street(...parts) {
  const [first = "", ...rest] = parts.flatMap((part) => String(part ?? "").split(/[\r\n]+/)).map(text).filter(Boolean);
  return rest.length > 0 ? `${first}\n${rest.join(", ")}` : first;
}

/**
 * @param {{name: string, code: string}[]} list the countries ERPNext knows
 * @returns {(value: unknown) => string} the name ERPNext gives a country, or the text itself when it knows none
 */
function countryNames(list) {
  const known = new Map(list.flatMap(({ name, code }) => [name, code].map((word) => [text(word).toLowerCase(), name])));
  return (value) => known.get(text(value).toLowerCase()) ?? text(value);
}

module.exports = { countryNames, mail, phone, street, text, vat };
