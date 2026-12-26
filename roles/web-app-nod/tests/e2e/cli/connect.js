const net = require("node:net");

const TIMEOUT_MS = 5_000;
const [host, port] = process.argv.slice(2);
const socket = net.connect({ host, port: Number(port) });

function report(state) {
  socket.destroy();
  console.log(state);
}

socket.setTimeout(TIMEOUT_MS);
socket.once("connect", () => report("open"));
socket.once("timeout", () => report("closed"));
socket.once("error", () => report("closed"));
