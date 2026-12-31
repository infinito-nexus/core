const { DatabaseSync } = require("node:sqlite");

const [path, url] = process.argv.slice(1);
const database = new DatabaseSync(path);
database.exec("CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY, url TEXT)");
if (url) {
  database.prepare("INSERT INTO bookmarks (url) VALUES (?)").run(url);
}
for (const row of database.prepare("SELECT url FROM bookmarks ORDER BY id").all()) {
  console.log(row.url);
}
