"use strict";

const CUT = "…";
const ADDRESS = /^[^\s@:,;<>"]+@[^\s@:,;<>"]+\.[^\s@:,;<>"]+$/;

const plain = (text) => String(text ?? "").replace(/\s+/g, " ").trim();
const cut = (text, most) => (text.length > most ? `${text.slice(0, most - 1)}${CUT}` : text);
const listOf = (questions) => [questions].flat();

/** @returns {string|undefined} the value when it can be a mail address */
const address = (value) => (ADDRESS.test(value ?? "") ? value : undefined);

/** @returns {boolean} whether the description of a form says word for word where the answers go */
const says = (description, notice) => plain(description).includes(plain(notice));

/** @returns {object[]} the questions a person means by a technical name or by the text of a question */
function meant(questions, wanted) {
  const byName = questions.filter(({ name }) => name === wanted);
  return byName.length > 0 ? byName : questions.filter(({ text }) => plain(text) === plain(wanted));
}

/** @returns {string|undefined} what is wrong with the table for this form */
function fault(questions, fields) {
  const wrong = Object.values(fields)
    .flatMap(listOf)
    .find((wanted) => meant(questions, wanted).length !== 1);
  if (wrong === undefined) {
    return undefined;
  }
  return `has ${meant(questions, wrong).length === 0 ? "no question" : "more than one question"} "${wrong}"`;
}

/**
 * @param {object[]} questions of the form
 * @param {Record<string, string|string[]>} fields the question each field of the other application takes, or a list of questions for its text
 * @param {{text: number, line: number}} most characters of the text and of a single value
 * @param {{answers: {questionId: number, text: string}[]}} submission
 * @returns {{values: Record<string, string>, told: string}} each single value, and every question of the table with its answer
 */
function values(questions, fields, most, { answers }) {
  const answered = (wanted) =>
    answers
      .filter(({ questionId }) => questionId === meant(questions, wanted)[0].id)
      .map(({ text }) => String(text ?? "").trim())
      .filter(Boolean)
      .join(", ");
  const single = Object.entries(fields).filter(([, wanted]) => !Array.isArray(wanted));
  const asked = [...new Set(Object.values(fields).flatMap(listOf))];
  const told = asked.map((wanted) => `${plain(meant(questions, wanted)[0].text)}\n${answered(wanted) || "-"}`).join("\n\n");
  return {
    values: Object.fromEntries(single.map(([field, wanted]) => [field, cut(plain(answered(wanted)), most.line)])),
    told: cut(told, most.text),
  };
}

/** @returns {string} what a person reads about an answer */
const letter = ({ told, link }) => `${told}\n\nSent through a form. Nobody has checked who wrote it.\n${link}`;

module.exports = { address, fault, letter, plain, says, values };
