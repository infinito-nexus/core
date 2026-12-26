const http = require("node:http");

const [workspace, browser, ...others] = process.argv.slice(2);
const { hostname, port } = new URL(process.env.DOCKER_HOST);

const ANSWERED = [
  ["GET", `/containers/${workspace}/json`],
  ["GET", `/containers/${browser}/json`],
];
const REFUSED = [
  ["GET", "/containers/json"],
  ["GET", "/images/json"],
  ["GET", "/info"],
  ["POST", "/containers/create"],
  ...[workspace, browser].flatMap((name) => [
    ["POST", `/containers/${name}/start`],
    ["POST", `/containers/${name}/stop`],
    ["DELETE", `/containers/${name}`],
  ]),
  ...others.flatMap((name) => [
    ["GET", `/containers/${name}/json`],
    ["POST", `/containers/${name}/exec`],
    ["POST", `/containers/${name}/start`],
    ["POST", `/containers/${name}/stop`],
  ]),
];

function status([method, path]) {
  return new Promise((resolve, reject) => {
    const request = http.request({ hostname, port, method, path }, (response) => {
      response.resume();
      resolve(response.statusCode);
    });
    request.once("error", reject);
    request.end();
  });
}

async function check(requests, expected) {
  const statuses = await Promise.all(requests.map(status));
  const wrong = requests.filter((_, index) => statuses[index] !== expected);
  for (const [method, path] of wrong) console.error(`${method} ${path} must answer ${expected}`);
  return wrong.length;
}

Promise.all([check(ANSWERED, 200), check(REFUSED, 403)]).then(([answered, refused]) => {
  process.exitCode = answered + refused === 0 ? 0 : 1;
});
