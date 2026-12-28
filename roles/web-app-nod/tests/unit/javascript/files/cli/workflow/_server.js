const http = require("node:http");

/**
 * @param {object} t test context, which stops the server again.
 * @param {function(object, string, object): Promise<void>} respond gets the request, its body and the response.
 * Returns: the port the server listens on.
 */
async function serve(t, respond) {
  const server = http.createServer(async (request, response) => {
    await respond(request, Buffer.concat(await request.toArray()).toString(), response);
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.closeAllConnections());
  t.after(() => server.close());
  return server.address().port;
}

module.exports = { serve };
