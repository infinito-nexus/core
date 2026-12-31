const element = (selector, root = document) => root.querySelector(selector);
const time = (value) => (value ? new Date(value).toLocaleString() : "");

function fill(table, rows) {
  table.hidden = rows.length === 0;
  element("tbody", table).replaceChildren(
    ...rows.map((cells) => {
      const row = document.createElement("tr");
      row.append(
        ...cells.map((text) => {
          const cell = document.createElement("td");
          cell.textContent = text;
          return cell;
        }),
      );
      return row;
    }),
  );
}

function section({ id, dryRun, runs, items, report }) {
  const part = element("#sync").content.cloneNode(true);
  element("section", part).dataset.sync = id;
  element("h2", part).textContent = id;
  element(".note", part).textContent = dryRun ? "Dry run: nothing is changed, the list shows what would be." : "";
  element(".report", part).replaceChildren(
    ...report.map((text) => {
      const line = document.createElement("li");
      line.textContent = text;
      return line;
    }),
  );
  fill(
    element(".runs", part),
    runs.map((run) => [time(run.startedAt), time(run.finishedAt), run.cause, run.changes, run.errors, run.message]),
  );
  fill(
    element(".items", part),
    items.map((item) => [item.key, item.state, item.tries, item.state === "failed" ? "" : time(item.nextTryAt), item.error]),
  );
  return part;
}

function lock(editor) {
  if (!editor) {
    return ["The flows are locked: each deploy restores the reviewed ones, and the editor is off."];
  }
  const link = document.createElement("a");
  link.href = editor;
  link.textContent = "Open the editor";
  return ["The flows are open for changes. ", link];
}

function standing(syncs, held) {
  if (held) {
    return "Every sync stands still: the flows or their passwords are not those of the last deploy. The next deploy brings them back.";
  }
  return syncs.length ? "" : "No sync is active.";
}

async function show() {
  const answer = await fetch("/runs.json");
  if (!answer.ok) {
    element("#state").textContent = "The entries of the runs cannot be read right now.";
    return;
  }
  const { editor, held, syncs } = await answer.json();
  element("#lock").replaceChildren(...lock(editor));
  element("#syncs").replaceChildren(...syncs.map(section));
  element("#state").textContent = standing(syncs, held);
}

show();
