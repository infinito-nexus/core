"use strict";

const assert = require("node:assert/strict");
const { existsSync } = require("node:fs");
const { basename } = require("node:path");
const test = require("node:test");

const { route } = require("./_posts");
const { ACCOUNTS, PublicError, RefusedError, World, answered, unreachable } = require("./_world");

const PICTURE = { id: "7", type: "image", url: "https://microblog.example/media/7.png", description: "A red square" };
const INSTAGRAM = [{ id: "acc-ig", slug: "instagram-press", platform: "instagram" }];

async function queued({ routes = [route({ targets: { accounts: ["x-press"] } })], post = {}, accounts = ACCOUNTS } = {}) {
  const world = new World(routes).started().post(101, post);
  world.desk.accounts = [...accounts];
  await world.run();
  return world;
}

const toInstagram = () => queued({ routes: [route({ targets: { accounts: ["instagram-press"] } })], post: { media_attachments: [PICTURE] }, accounts: INSTAGRAM });

const failing = (error, matches) => (call) => (matches(call) ? error : null);
const creating = ({ method, path }) => method === "POST" && path.endsWith("/publications");
const publishing = ({ path }) => path.endsWith("/publish-now");

test("a route in review leaves a draft and publishes nothing", async () => {
  const world = await queued({ routes: [route({ mode: "review" })] });
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["drafted", "drafted"], []]);
  assert.equal(world.desk.publications.size, 2);
});

test("a route in auto publishes, and the text for X carries no link", async () => {
  const world = await queued({ routes: [route()] });
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["submitted", "submitted"], ["pub-1", "pub-2"]]);
  const texts = [...world.desk.publications.values()].map(({ source_text }) => source_text);
  assert.deepEqual(texts, ["Post 101", "Post 101\n\nhttps://microblog.example/@press/101"]);
  const { metadata, workspace_id } = world.desk.publications.get("pub-1");
  const { crossposter_content: mark, ...origin } = metadata;
  assert.deepEqual([origin, workspace_id], [{ crossposter_route: "press", crossposter_source: "https://microblog.example/@press/101" }, "workspace-1"]);
  assert.match(mark, /^[0-9a-f]{64}$/);
});

test("a failure that may pass is tried again after a growing pause, until the tries are spent", async () => {
  const world = await queued();
  world.failing = failing(answered(503), creating);
  await world.run();
  const [row] = world.database.items;
  assert.deepEqual([row.state, row.attempts, row.last_error, row.next_attempt_at - world.now], ["pending", 1, "answered 503", 30_000]);
  assert.equal((await world.run())["post 1"], "waiting");
  world.minutes += 1;
  await world.run();
  assert.deepEqual([row.attempts, row.next_attempt_at - world.now], [2, 60_000]);
  world.minutes += 1;
  await world.run();
  assert.deepEqual([row.state, row.attempts], ["dead_lettered", 3]);
  assert.equal(world.desk.publications.size, 0);
});

test("the pause a server asks for is kept", async () => {
  const world = await queued();
  world.failing = failing(answered(429, { headers: { "retry-after": "900" } }), creating);
  await world.run();
  assert.equal(world.database.items[0].next_attempt_at - world.now, 900_000);
});

test("a try after the publication exists goes on with that publication", async () => {
  const world = await queued();
  world.failing = failing(answered(502), publishing);
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].publication_id], [["pending"], "pub-1"]);
  world.failing = () => null;
  world.minutes += 1;
  await world.run();
  assert.deepEqual([world.states(), world.desk.keys.length, world.desk.published()], [["submitted"], 1, ["pub-1"]]);
});

test("a run that ends before it could write anything down publishes nothing twice", async () => {
  const world = await queued();
  const { update } = world.database;
  world.database.update = () => {
    throw new Error("the connection is gone");
  };
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["pending"], ["pub-1"]]);
  world.database.update = update;
  await world.run();
  assert.deepEqual([world.states(), world.desk.keys.length, world.desk.publications.size], [["submitted"], 1, 1]);
  assert.equal(world.calls.filter(({ url }) => url.endsWith("/publish-now")).length, 1);
});

test("the media come from the post as it is now, with the token of the source", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  world.source.known.at(-1).media_attachments = [{ ...PICTURE, url: "https://microblog.example/media/7-optimised.png" }];
  await world.run();
  const [{ url, headers, trusted }] = world.downloads;
  assert.deepEqual([url, headers, trusted], ["https://microblog.example/media/7-optimised.png", { Authorization: "Bearer source-token" }, ["https://microblog.example"]]);
  const [{ media_id, alt_text }] = world.desk.publications.get("pub-1").media;
  assert.deepEqual([media_id, alt_text], ["media-1", "A red square"]);
  assert.equal(world.desk.validated, 1);
});

const HELD_BACK = { "with the opt-out tag": { tags: [{ name: "nocrosspost" }] }, "that is no longer public": { visibility: "private" } };

for (const [words, change] of Object.entries(HELD_BACK)) {
  for (const [kind, media_attachments] of Object.entries({ text: [], picture: [PICTURE] })) {
    test(`a waiting ${kind} ${words} never leaves its source`, async () => {
      const world = await queued({ post: { media_attachments } });
      Object.assign(world.source.known.at(-1), change);
      const outcomes = await world.runs(3);
      const [row] = world.database.items;
      assert.deepEqual([world.desk.publications.size, world.uploads, world.mails], [0, [], []]);
      assert.deepEqual([row.state, row.last_error], ["discarded", `the route leaves the post out now: ${words.includes("tag") ? "opt-out" : "visibility"}`]);
      assert.deepEqual(outcomes, [{ "post 1": "done" }, {}, {}]);
    });
  }
}

test("a post its author holds back while its media are on their way stays a draft", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  world.download = () => {
    Object.assign(world.source.known.at(-1), HELD_BACK["with the opt-out tag"]);
    return "picture";
  };
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["discarded"], []]);
});

test("a post its author holds back between two tries stays a draft", async () => {
  const world = await queued();
  world.failing = failing(answered(502), publishing);
  await world.run();
  world.failing = () => null;
  Object.assign(world.source.known.at(-1), HELD_BACK["with the opt-out tag"]);
  world.minutes += 1;
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["discarded"], []]);
});

const TAKEN_BACK = {
  "gets the opt-out tag": (known) => Object.assign(known.at(-1), HELD_BACK["with the opt-out tag"]),
  "is deleted": (known) => known.pop(),
};

for (const [words, takeBack] of Object.entries(TAKEN_BACK)) {
  test(`a post that is public already counts as sent when it ${words}`, async () => {
    const world = await queued();
    await refusingToPublish(world);
    world.desk.publications.get("pub-1").status = "published";
    takeBack(world.source.known);
    await world.run();
    assert.deepEqual([world.states(), world.mails], [["submitted"], []]);
  });
}

for (const [words, error] of Object.entries({ "asks to wait": answered(429), "is down": unreachable() })) {
  test(`a source that ${words} costs no post`, async () => {
    const world = await queued();
    world.failing = failing(error, ({ path }) => path.endsWith("/statuses/101"));
    await world.run();
    assert.deepEqual([world.states(), world.desk.publications.size], [["pending"], 0]);
    world.failing = () => null;
    world.minutes += 60;
    await world.run();
    assert.deepEqual([world.states(), world.desk.published()], [["submitted"], ["pub-1"]]);
  });
}

/** @param {World} world whose OpenPost creates the publication, while its answer never arrives */
async function losingTheAnswer(world) {
  const { desk } = world;
  desk.create = (...input) => {
    Object.getPrototypeOf(desk).create.apply(desk, input);
    throw Object.assign(new PublicError("gave no answer (TimeoutError)"), { status: null, transient: true, refused: false, headers: {} });
  };
  await world.run();
  delete desk.create;
  world.minutes += 60;
}

const refusingToPublish = async (world) => {
  world.failing = failing(answered(502), publishing);
  await world.run();
  world.failing = () => null;
  world.minutes += 60;
};

for (const [words, firstTry] of Object.entries({ "whose answer got lost": losingTheAnswer, "that could not publish": refusingToPublish })) {
  test(`a post its author corrects after a try ${words} goes out once, as it is now`, async () => {
    const world = await queued({ post: { media_attachments: [PICTURE] } });
    await firstTry(world);
    assert.deepEqual([world.states(), world.desk.published()], [["pending"], []]);
    Object.assign(world.source.known.at(-1), { content: "<p>Corrected</p>", media_attachments: [{ ...PICTURE, description: "A blue square" }] });
    await world.run();
    const [{ source_text, title, media, metadata }, ...more] = world.desk.publications.values();
    assert.deepEqual([world.states(), world.desk.published(), more], [["submitted"], ["pub-1"], []]);
    assert.deepEqual([source_text, title, media.map(({ alt_text }) => alt_text)], ["Corrected", "Corrected", ["A blue square"]]);
    assert.equal(metadata.crossposter_source, "https://microblog.example/@press/101");
  });
}

test("a draft an editor changes at the same moment is tried again and not given up", async () => {
  const world = await queued();
  await refusingToPublish(world);
  world.source.known.at(-1).content = "<p>Corrected</p>";
  world.failing = failing(Object.assign(answered(409), { transient: false }), ({ method }) => method === "PUT");
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["pending"], []]);
});

test("a draft an editor publishes while the corrected media are on their way counts as sent", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  await refusingToPublish(world);
  world.source.known.at(-1).content = "<p>Corrected</p>";
  world.download = () => {
    world.desk.publications.get("pub-1").status = "published";
    return "picture";
  };
  await world.run();
  assert.deepEqual([world.states(), world.desk.publications.size, world.mails], [["submitted"], 1, []]);
});

test("a draft for the editors holds the post as its author corrected it with a warning", async () => {
  const world = await queued();
  await refusingToPublish(world);
  Object.assign(world.source.known.at(-1), { content: "<p>Corrected</p>", spoiler_text: "Careful" });
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["drafted"], []]);
  assert.match(world.desk.publications.get("pub-1").source_text, /Corrected/);
});

test("a post its author corrects stays the draft an editor may have changed already", async () => {
  const world = await queued({ routes: [route({ mode: "review", targets: { accounts: ["x-press"] } })] });
  await losingTheAnswer(world);
  world.desk.publications.get("pub-1").source_text = "Words of the editor";
  world.source.known.at(-1).content = "<p>Corrected</p>";
  await world.run();
  const [{ source_text }, ...more] = world.desk.publications.values();
  assert.deepEqual([world.states(), world.database.items[0].publication_id, source_text, more], [["drafted"], "pub-1", "Words of the editor", []]);
});

test("a post its author holds back after a try whose answer got lost stays a draft", async () => {
  const world = await queued();
  await losingTheAnswer(world);
  Object.assign(world.source.known.at(-1), HELD_BACK["with the opt-out tag"]);
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["discarded"], []]);
});

test("a try OpenPost still works on is waited for", async () => {
  const world = await queued();
  world.failing = failing(Object.assign(answered(409), { transient: false }), creating);
  await world.run();
  assert.deepEqual([world.states(), world.desk.publications.size], [["pending"], 0]);
});

test("a post its author deleted before it left its source goes nowhere", async () => {
  const world = await queued();
  world.source.known.pop();
  await world.run();
  assert.deepEqual([world.states(), world.desk.publications.size], [["dead_lettered"], 0]);
});

test("media on another origin never see the token of the source", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "https://store.example/bucket/7.png" }] } });
  await world.run();
  assert.deepEqual(world.downloads.map(({ url, headers }) => [url, headers]), [["https://store.example/bucket/7.png", {}]]);
});

test("a file lies under its number and never under its remote name, and is gone after the run", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "https://microblog.example/..%2F..%2Fetc%2Fpasswd.png" }] } });
  await world.run();
  const [{ target }] = world.downloads;
  assert.deepEqual([basename(target), existsSync(target)], ["media-0.png", false]);
  assert.equal(world.desk.media[0].filename, "media-0.png");
});

test("media the source has not ready yet are asked for again", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  world.download = () => {
    throw answered(404);
  };
  await world.run();
  const [row] = world.database.items;
  assert.deepEqual([row.state, row.last_error], ["pending", "the source media is not available yet: answered 404"]);
});

test("media at an address nobody may load end the post at once", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "file:///etc/passwd" }] } });
  world.download = () => {
    throw new RefusedError("file:///etc/passwd is no address of a web server");
  };
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].attempts, world.desk.media], [["dead_lettered"], 1, []]);
});

test("a picture for Instagram becomes a JPEG", async () => {
  const world = await toInstagram();
  await world.run();
  assert.deepEqual([world.states(), world.uploads.map(({ content }) => content)], [["submitted"], ["jpeg of picture"]]);
  assert.deepEqual([world.desk.media[0].mime_type, world.desk.media[0].filename], ["image/jpeg", "media-0-converted.jpg"]);
});

test("a picture that is none, breaks or is too large ends the post at once", async () => {
  const world = await toInstagram();
  world.toJpeg = () => {
    throw Object.assign(new PublicError("The picture cannot be read"), { transient: false });
  };
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].last_error], [["dead_lettered"], "The picture cannot be read"]);
});

test("a refusal of OpenPost ends the post at once", async () => {
  const world = await queued();
  world.failing = failing(Object.assign(answered(422, { answer: '{"error":"too long"}' }), { transient: false }), creating);
  const { "post 1": outcome } = await world.run();
  assert.match(outcome, /@press\/101 to x: answered 422: \{"error":"too long"\}/);
  assert.deepEqual([world.states(), world.database.items[0].last_error], [["dead_lettered"], 'answered 422: {"error":"too long"}']);
});

test("a fault of the program itself is not counted as a try", async () => {
  const world = await queued();
  world.failing = failing(new TypeError("undefined is not a function"), creating);
  assert.equal((await world.run())["post 1"], "undefined is not a function");
  assert.deepEqual([world.states(), world.database.items[0].attempts], [["pending"], 0]);
});
