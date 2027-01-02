const { loadInternals } = require(process.env.INTERNALS);

const { ANSI } = loadInternals(process.env.WORKSPACE_UTILS, ["ANSI"], {}, {});
const { outputTail } = loadInternals(process.env.FIXTURE, ["outputTail"], { "./personas/utils/workspace": { ANSI } }, { Buffer, URL, URLSearchParams });

process.stdout.write(`${JSON.stringify(outputTail(JSON.parse(process.env.LINES)))}\n`);
