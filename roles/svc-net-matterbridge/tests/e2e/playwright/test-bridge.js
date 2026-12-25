const { test, expect } = require("./onion-test");
const { decodeDotenvJsonList } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { openMattermost, openMatrix } = require("./chats");

const pairs = decodeDotenvJsonList(process.env.MATTERBRIDGE_CHANNELS_JSON, "MATTERBRIDGE_CHANNELS_JSON");
const unlistedChannel = ["off-topic", "town-square"].find((name) => !pairs.some((pair) => pair.mattermost === name));

/**
 * Args:
 *   name: what the message is about.
 *
 * Returns:
 *   A text no other message holds.
 */
function unique(name) {
  return `${name} ${crypto.randomUUID()}`;
}

/**
 * Args:
 *   source: { place, signature } of the side the message is written on.
 *   target: { place } of the other side.
 *   text: the message.
 *
 * Returns:
 *   Resolves once the message stands on the other side, exactly once and with its author.
 */
async function carry(source, target, text) {
  await source.place.write(text);
  await expect
    .poll(() => target.place.read(text), {
      timeout: resolveTimeout(60_000),
      message: `"${text}" must arrive on the other side with the name of its author`,
    })
    .toEqual([`${source.signature}${text}`]);
}

/**
 * Args:
 *   body: receives the listed pairs, each { mattermost, matrix } with { place, signature } per side, and
 *   { channel, room }, which open a place that is not on the list.
 *
 * Returns:
 *   Resolves after the body ran and every message it wrote is gone.
 */
async function withChats(body) {
  test.skip(pairs.length === 0, "services.matterbridge.channels names no pair");
  test.setTimeout(resolveTimeout(60_000 + 120_000 * pairs.length)); // slowest step: two waits of 60 s per pair
  const opened = [];
  const places = [];
  const keep = (place) => {
    places.push(place);
    return place;
  };
  try {
    const mattermost = await openMattermost();
    opened.push(mattermost);
    const matrix = await openMatrix();
    opened.push(matrix);
    const listed = [];
    for (const pair of pairs) {
      listed.push({
        mattermost: { place: keep(await mattermost.open(pair.mattermost)), signature: mattermost.signature },
        matrix: { place: keep(await matrix.open(pair.matrix)), signature: matrix.signature },
      });
    }
    await body(listed, {
      channel: async () => keep(await mattermost.open(unlistedChannel)),
      room: async () => keep(await matrix.openPrivate()),
    });
  } finally {
    for (const cleanup of [...places.map((place) => place.clean), ...opened.map((chat) => chat.close)]) {
      await cleanup().catch((error) => console.warn(`cleanup: ${error.message}`));
    }
  }
}

/**
 * Args:
 *   source: the side the message is written on.
 *   target: the other side.
 *
 * Returns:
 *   Resolves when one message crossed once and no copy of it came back. The bridge reads the target in order, so a
 *   copy that comes back stands on the source before the answer does.
 */
async function crossesOnce(source, target) {
  const text = unique("message");
  await carry(source, target, text);
  await carry(target, source, unique("answer"));
  expect(await source.place.read(text), "no copy may come back to the side it was written on").toEqual([text]);
  expect(await target.place.read(text), "the message may arrive only once").toEqual([`${source.signature}${text}`]);
}

test("administrator: a message written in Mattermost arrives in Matrix once and with its author", async () => {
  await withChats(async (listed) => {
    for (const { mattermost, matrix } of listed) {
      await crossesOnce(mattermost, matrix);
    }
  });
});

test("administrator: a message written in Matrix arrives in Mattermost once and with its author", async () => {
  await withChats(async (listed) => {
    for (const { mattermost, matrix } of listed) {
      await crossesOnce(matrix, mattermost);
    }
  });
});

test("administrator: a channel and a room that are not on the list stay apart", async () => {
  test.skip(pairs.length > 0 && !unlistedChannel, "every channel the bot is a member of by default is on the list");
  await withChats(async ([{ mattermost, matrix }, ...others], unlisted) => {
    const [channel, room] = [await unlisted.channel(), await unlisted.room()];
    const secret = unique("unlisted");
    await channel.write(secret);
    await room.write(secret);
    const listed = unique("listed");
    await carry(mattermost, matrix, listed);
    await carry(matrix, mattermost, unique("answer"));
    expect(await mattermost.place.read(secret), "the unlisted room must not reach the listed channel").toEqual([]);
    expect(await matrix.place.read(secret), "the unlisted channel must not reach the listed room").toEqual([]);
    for (const place of [channel, room, ...others.flatMap((pair) => [pair.mattermost.place, pair.matrix.place])]) {
      expect(await place.read(listed), "the listed channel must reach nothing but its own room").toEqual([]);
    }
  });
});
