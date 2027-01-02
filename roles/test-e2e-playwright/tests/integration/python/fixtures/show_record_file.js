const c = require(process.argv[1]);
const r = c.reporter.find((e) => String(e[0]).includes("last-failed"));
console.log(r ? r[1].outputFile : "");
