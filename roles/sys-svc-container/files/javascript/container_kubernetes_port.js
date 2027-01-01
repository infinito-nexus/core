/*
 * Args: a port of this container.
 * Input: one HTTP request that asks to close the connection behind the answer.
 * Output: the answer as the server on the port sends it.
 */
const { connect } = require("node:net");

const server = connect(Number(process.argv[1]), "127.0.0.1");
server.on("error", (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
process.stdin.pipe(server, { end: false });
server.pipe(process.stdout);
server.on("close", () => process.stdin.destroy());
